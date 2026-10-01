"""Registro das consultas executadas (/consultas-executadas) e a IA usando o /onde-esta."""
import json
from datetime import datetime

import pytest
from langchain_core.messages import AIMessage

import core.agent as agent_mod
from core import query_log as ql
from core import value_search as vs
from core.config import AppSettings
from tests.conftest import pg_settings
from tools import database_tools as db

R = db.QueryResult


def use_script(monkeypatch, *messages):
    import langchain_openai
    from tests.fake_llm import ScriptedChatModel

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    model = ScriptedChatModel(script=list(messages))
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: model)
    return model


# --------------------------------- registro ---------------------------------- #
def test_record_and_report(tmp_path):
    qlog = ql.QueryLog(tmp_path / "log.jsonl")
    qlog.record(source="sql", sql="SELECT  login\n FROM usuarios", params=None, profile="Produção",
                result=R(["login"], [("a",), ("b",)], True), elapsed_ms=12,
                now=datetime(2026, 10, 1, 9, 0))
    qlog.record(source="ia", sql="SELECT * FROM pedidos WHERE id = :id", params={"id": 7},
                profile="", error="relation \"pedidos\" does not exist", elapsed_ms=3,
                now=datetime(2026, 10, 1, 9, 5))
    text = ql.report(qlog)
    assert text.index("| 1 | 01/10/2026 09:05:00 | IA | — | ⚠ erro |") < text.index("| 2 |")
    assert "| 2 | 01/10/2026 09:00:00 | /sql | Produção | 2+ | 12 ms | `SELECT login FROM usuarios` |" in text
    only_ai = ql.report(qlog, "ia")
    assert "pela IA" in only_ai and "/sql |" not in only_ai
    detail = ql.report(qlog, "1")
    assert "```sql\nSELECT * FROM pedidos WHERE id = :id\n```" in detail
    assert "Parâmetros: `id` = 7" in detail and "Erro: relation" in detail
    assert "Para rodar de novo: `/sql SELECT login FROM usuarios`" in ql.report(qlog, "2")
    assert "Não há a consulta nº 9" in ql.report(qlog, "9")
    assert ql.report(qlog, "xyz").startswith("Uso:")


def test_log_is_bounded_and_survives_bad_lines(tmp_path, monkeypatch):
    monkeypatch.setattr(ql, "MAX_ENTRIES", 3)
    path = tmp_path / "log.jsonl"
    path.write_text("{quebrado\n", encoding="utf-8")
    qlog = ql.QueryLog(path)
    for i in range(5):
        qlog.record(source="sql", sql=f"SELECT {i}", params=None, profile="")
    assert [e["sql"] for e in qlog.entries()] == ["SELECT 2", "SELECT 3", "SELECT 4"]


def test_disabled_log_writes_nothing(tmp_path):
    qlog = ql.QueryLog(tmp_path / "log.jsonl", enabled=False)
    qlog.record(source="sql", sql="SELECT 1", params=None, profile="")
    assert not (tmp_path / "log.jsonl").exists()
    assert "desligada" in ql.report(qlog)


# ------------------------------ o que é registrado --------------------------- #
def test_only_audited_queries_are_logged(workdir, no_openai_key, monkeypatch):
    monkeypatch.setattr(db, "_run_readonly_query", lambda sql, cfg, params=None: (
        db.validate_select(sql) and R(["x"], [(1,)], False)))
    agent = agent_mod.build_agent(AppSettings(save_history=True))
    agent.invoke("/sql SELECT 1")
    db.run_readonly_query("SELECT 2", agent.db_cfg)  # interno (sem audited): fora do registro
    with db.audited("sql"):
        with pytest.raises(db.QueryRejected):
            db.run_readonly_query("DELETE FROM x", agent.db_cfg)  # bloqueada também é registrada
    entries = agent.query_log.entries()
    assert [(e["origem"], e["sql"], e["linhas"]) for e in entries[:1]] == [("sql", "SELECT 1", 1)]
    assert entries[1]["erro"].startswith("apenas SELECT") and len(entries) == 2
    reply = agent.invoke("/consultas-executadas")
    assert "| 2 |" in reply and "`SELECT 1`" in reply


def test_history_off_means_no_log(workdir, no_openai_key, monkeypatch):
    monkeypatch.setattr(db, "_run_readonly_query", lambda sql, cfg, params=None: R(["x"], [], False))
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent.invoke("/sql SELECT 1")
    assert not (workdir / "data" / "consultas_executadas.jsonl").exists()


def test_ai_queries_are_logged_as_ia(workdir, monkeypatch):
    monkeypatch.setattr(db, "_run_readonly_query",
                        lambda sql, cfg, params=None: R(["n"], [(3,)], False))
    use_script(monkeypatch,
               AIMessage("", tool_calls=[{"name": "consultar_banco", "id": "c1",
                                          "args": {"sql": "SELECT count(*) AS n FROM pedidos"}}]),
               AIMessage("São 3 pedidos."))
    agent = agent_mod.build_agent(AppSettings(save_history=True))
    agent.invoke("quantos pedidos?")
    (entry,) = agent.query_log.entries()
    assert entry["origem"] == "ia" and entry["sql"] == "SELECT count(*) AS n FROM pedidos"
    assert "| IA |" in agent.invoke("/consultas-executadas ia")


def test_hook_failure_never_breaks_query(workdir, no_openai_key, monkeypatch):
    monkeypatch.setattr(db, "_run_readonly_query", lambda sql, cfg, params=None: R(["x"], [], False))
    monkeypatch.setattr(db, "audit_hook", lambda **kw: 1 / 0)
    with db.audited("sql"):
        assert db.run_readonly_query("SELECT 1", None).columns == ["x"]


def test_backup_skips_query_log():
    from core import backup

    assert "consultas_executadas.jsonl" in backup.EXCLUDED_NAMES


# ------------------------------- IA + /onde-esta ----------------------------- #
def test_ai_finds_value(workdir, monkeypatch):
    seen = []
    monkeypatch.setattr(vs, "search", lambda value, cfg, schema, **kw: seen.append(
        (value, schema)) or vs.SearchResult(
        matches=[(vs.Table("public", "clientes", 10, ["cpf"]), "cpf", 1)], searched=4))
    model = use_script(monkeypatch,
                       AIMessage("", tool_calls=[{"name": "procurar_valor_no_banco", "id": "c1",
                                                  "args": {"valor": "529.982.247-25",
                                                           "esquema": "vendas"}}]),
                       AIMessage("Está em clientes.cpf."))
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert agent.invoke("em que tabela está esse CPF?") == "Está em clientes.cpf."
    assert seen == [("529.982.247-25", "vendas")]
    result = model.seen[1][-1].content
    assert "| `clientes` | `cpf` | 1 |" in result and "529.982.247-25" not in result  # LGPD


@pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
def test_log_on_real_database(workdir, no_openai_key):
    cfg = pg_settings()
    agent = agent_mod.build_agent(AppSettings(
        save_history=True, pg_host=cfg["host"], pg_port=cfg["port"],
        pg_database=cfg["database"], pg_user=cfg["readonly_user"]))
    agent.invoke("/sql SELECT login FROM usuarios")
    agent.invoke("/onde-esta maria")  # interno: não entra no registro
    lines = (workdir / "data" / "consultas_executadas.jsonl").read_text(encoding="utf-8")
    entries = [json.loads(line) for line in lines.splitlines()]
    assert len(entries) == 1 and entries[0]["linhas"] == 2 and entries[0]["banco"] == "Padrão"
