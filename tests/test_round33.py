"""/saude-banco: check-up do PostgreSQL (conexões, consultas longas, bloqueios…)."""
import os
import threading
import time

import pytest
from langchain_core.messages import AIMessage

import core.agent as agent_mod
from core import db_health
from core.config import AppSettings
from tests.conftest import pg_settings
from tools import database_tools as db

R = db.QueryResult


def healthy(**over):
    results = {
        "conexoes": R(["ativas", "total", "maximo"], [(2, 10, 100)], False),
        "longas": R(["pid", "usuario", "segundos", "consulta"], [], False),
        "bloqueios": R(["pid", "usuario", "bloqueado_por", "segundos", "consulta"], [], False),
        "ociosas": R(["pid", "usuario", "segundos", "ultima_consulta"], [], False),
        "banco": R(["tamanho", "cache", "leituras", "deadlocks"], [("2 GB", 99.2, 500000, 0)], False),
    }
    results.update(over)
    return results


def by_name(checks):
    return {c.name: c for c in checks}


# --------------------------------- avaliação --------------------------------- #
def test_all_good():
    checks = by_name(db_health.evaluate(healthy()))
    assert checks["Conexões"].icon == "✅" and "10 de 100 (10%)" in checks["Conexões"].status
    assert checks["Cache"].status == "99.2% das leituras vêm da memória"
    assert checks["Tamanho"].status == "2 GB"
    report = db_health.report(list(checks.values()), "**Produção**")
    assert report.startswith("## Saúde do banco **Produção** — ✅ nada preocupante agora")


def test_problems_are_flagged():
    checks = by_name(db_health.evaluate(healthy(
        conexoes=R(["ativas", "total", "maximo"], [(40, 85, 100)], False),
        longas=R(["pid", "usuario", "segundos", "consulta"],
                 [(321, "erp", 754, "SELECT *\n  FROM pedidos")], False),
        bloqueios=R(["pid", "usuario", "bloqueado_por", "segundos", "consulta"],
                    [(400, "app", [321], 65, "UPDATE pedidos SET x = 1")], False),
        ociosas=R(["pid", "usuario", "segundos", "ultima_consulta"],
                  [(77, "joao", 4000, "BEGIN")], False),
        banco=R(["tamanho", "cache", "leituras", "deadlocks"], [("9 GB", 88.0, 900000, 3)], False),
    )))
    assert checks["Conexões"].icon == "⚠"
    assert checks["Consultas longas"].details == ["pid 321 (erp), há 12 min: `SELECT * FROM pedidos`"]
    assert checks["Bloqueios"].icon == "🔴"
    assert checks["Bloqueios"].details[0].startswith("pid 400 (app), há 1 min, esperando o pid 321")
    assert checks["Transações esquecidas"].details[0].startswith("pid 77 (joao), há 1h06")
    assert checks["Cache"].icon == "⚠" and checks["Deadlocks"].icon == "⚠"
    report = db_health.report(list(checks.values()), "")
    assert "🔴 há sessões travadas agora" in report and "com o DBA" in report


def test_partial_failure_and_low_usage():
    checks = by_name(db_health.evaluate(healthy(
        longas="permissão negada para pg_stat_activity",
        banco=R(["tamanho", "cache", "leituras", "deadlocks"], [("8 MB", None, 0, 0)], False))))
    assert checks["Consultas longas"].icon == "❔" and "permissão negada" in checks[
        "Consultas longas"].status
    assert checks["Cache"].icon == "ℹ" and checks["Conexões"].icon == "✅"


def test_run_keeps_going_and_stops_when_offline():
    def runner(sql, cfg):
        if "pg_blocking_pids" in sql:
            raise RuntimeError("permission denied\ndetalhe")
        return R(["x"], [], False)

    results = db_health.run(None, runner)
    assert results["bloqueios"] == "permission denied" and isinstance(results["banco"], R)

    def offline(sql, cfg):
        raise db.DatabaseUnavailable("sem rede")

    with pytest.raises(db.DatabaseUnavailable):
        db_health.run(None, offline)


def test_queries_pass_read_only_validation():
    for sql in db_health.QUERIES.values():
        db.validate_select(sql)


# ---------------------------------- comando ---------------------------------- #
def test_command_without_database(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert agent.invoke("/saude-banco").startswith("🔴 Banco ")
    assert "não existe" in agent.invoke("/saude-banco naoexiste")
    catalog = agent.completion_catalog()
    assert "/saude-banco" in [c[0] for c in catalog.commands]


def test_ai_checks_health(workdir, monkeypatch):
    import langchain_openai
    from tests.fake_llm import ScriptedChatModel

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(db_health, "run", lambda cfg: healthy(
        bloqueios=R(["pid", "usuario", "bloqueado_por", "segundos", "consulta"],
                    [(9, "maria@empresa.com", [8], 30, "SELECT 1")], False)))
    model = ScriptedChatModel(script=[
        AIMessage("", tool_calls=[{"name": "verificar_saude_banco", "id": "c1", "args": {}}]),
        AIMessage("Há uma sessão travada."),
    ])
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: model)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert agent.invoke("o sistema está travando") == "Há uma sessão travada."
    tool_result = model.seen[1][-1].content
    assert "🔴" in tool_result and "maria@empresa.com" not in tool_result  # LGPD


# ---------------------------- banco de verdade ------------------------------- #
@pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
def test_real_database_detects_lock(workdir, no_openai_key):
    import psycopg

    cfg = pg_settings()
    agent = agent_mod.build_agent(AppSettings(
        save_history=False, pg_host=cfg["host"], pg_port=cfg["port"],
        pg_database=cfg["database"], pg_user=cfg["readonly_user"]))
    assert "✅ nada preocupante agora" in agent.invoke("/saude-banco")

    def connect():
        return psycopg.connect(host=cfg["host"], port=cfg["port"], dbname=cfg["database"],
                               user=cfg["admin_user"], password=os.environ.get("PG_PASSWORD"))

    holder, waiter = connect(), connect()
    try:
        holder.execute("SELECT id FROM usuarios WHERE id = 1 FOR UPDATE")  # abre a transação
        waiter.execute("SET lock_timeout = '15s'")
        thread = threading.Thread(target=lambda: waiter.execute(
            "SELECT id FROM usuarios WHERE id = 1 FOR UPDATE"), daemon=True)
        thread.start()
        for _ in range(50):
            reply = agent.invoke("/saude-banco")
            if "🔴" in reply:
                break
            time.sleep(0.1)
        assert "🔴 há sessões travadas agora" in reply
        assert f"esperando o pid {holder.info.backend_pid}" in reply
    finally:
        holder.rollback()
        thread.join(5)
        waiter.rollback()
        holder.close()
        waiter.close()
