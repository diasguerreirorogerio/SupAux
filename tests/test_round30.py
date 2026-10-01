"""/explicar-sql: estrutura da consulta, plano do banco (EXPLAIN) e alertas de lentidão."""
import pytest
from langchain_core.messages import AIMessage

import core.agent as agent_mod
from core import sql_explain as se
from core.config import AppSettings
from tests.conftest import pg_settings
from tools import database_tools as db
from tools import saved_queries as saved


# ------------------------------- estrutura ----------------------------------- #
def test_structure_of_join_query():
    lines = se.structure(
        "SELECT p.id, c.nome FROM pedidos p LEFT JOIN clientes c ON c.id = p.cliente_id "
        "WHERE p.status = :status ORDER BY p.criado_em DESC LIMIT 50")
    text = "\n".join(lines)
    assert "**Lê de:** `pedidos` (p)" in text
    assert "junção LEFT" in text and "`c.id = p.cliente_id`" in text
    assert "**Filtra:** `p.status = :status`" in text
    assert "**Ordena por:** `p.criado_em DESC`" in text and "**Limite:** 50" in text
    assert "**Parâmetros:** `:status`" in text


def test_structure_warnings_and_extras():
    text = "\n".join(se.structure("SELECT * FROM usuarios"))
    assert "todas as colunas (`*`)" in text and "traz todas as linhas" in text
    text = "\n".join(se.structure(
        "WITH x AS (SELECT status FROM pedidos) SELECT status, count(*) FROM x "
        "GROUP BY status HAVING count(*) > 5"))
    assert "**Etapas nomeadas (WITH):** `x`" in text and "**Agrupa por:** `status`" in text
    assert "**Só grupos onde:** `COUNT(*) > 5`" in text and "(`*`)" not in text
    assert "Filtra" not in "\n".join(se.structure("SELECT 1"))


# --------------------------------- plano ------------------------------------- #
BIG_PLAN = {
    "Node Type": "Sort", "Plan Rows": 250000, "Total Cost": 180000.5, "Sort Key": ["criado_em"],
    "Plans": [{"Node Type": "Seq Scan", "Relation Name": "pedidos", "Plan Rows": 250000,
               "Filter": "(status = 'ABERTO'::text)", "Total Cost": 90000}],
}


def test_plan_alerts_for_heavy_plan():
    alerts = se.plan_alerts(BIG_PLAN)
    assert any("Leitura completa da tabela `pedidos` (~250.000 linhas)" in a
               and "(status = 'ABERTO'::text)" in a for a in alerts)
    assert any("Ordenação de ~250.000 linhas" in a for a in alerts)
    assert any("Custo estimado alto (180.000)" in a for a in alerts)
    report = se.plan_report(BIG_PLAN)
    assert "→ Sort — ~250.000 linha(s); ordem: criado_em" in report
    assert "  → Seq Scan em pedidos — ~250.000 linha(s)" in report


def test_plan_without_problems():
    plan = {"Node Type": "Index Scan", "Relation Name": "usuarios", "Index Name": "usuarios_pkey",
            "Plan Rows": 1, "Total Cost": 8.3, "Index Cond": "(id = 1)"}
    assert se.plan_alerts(plan) == []
    report = se.plan_report(plan)
    assert "Index Scan em usuarios (índice usuarios_pkey)" in report and "✅" in report


def test_plan_is_truncated():
    node = {"Node Type": "Result", "Plan Rows": 1}
    root = node
    for _ in range(40):
        child = {"Node Type": "Result", "Plan Rows": 1}
        node["Plans"] = [child]
        node = child
    assert se.plan_report(root).count("→") == se.MAX_PLAN_LINES


# -------------------------------- comando ------------------------------------ #
def test_command_without_database(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert agent.invoke("/explicar-sql").startswith("Uso: `/explicar-sql")
    reply = agent.invoke("/explicar-sql SELECT login FROM usuarios WHERE bloqueado_ate > now()")
    assert reply.startswith("## O que a consulta faz")
    assert "**Lê de:** `usuarios`" in reply and "Plano do banco não disponível" in reply
    assert agent.invoke("/explicar-sql DELETE FROM usuarios").startswith("⛔ Consulta bloqueada")


def test_command_uses_saved_query_and_last_sql(workdir, no_openai_key, monkeypatch):
    (workdir / "data" / "consultas").mkdir(parents=True, exist_ok=True)
    (workdir / "data" / "consultas" / "bloqueados.sql").write_text(
        "-- Usuários bloqueados\nSELECT login FROM usuarios WHERE login = :login", encoding="utf-8")
    monkeypatch.setattr(saved, "QUERIES_DIR", workdir / "data" / "consultas")
    seen = []
    monkeypatch.setattr(db, "explain_query", lambda sql, cfg, values: seen.append(values) or BIG_PLAN)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    reply = agent.invoke("/explicar-sql bloqueados login=maria")
    assert "**Parâmetros:** `:login`" in reply and "Leitura completa" in reply
    assert seen == [{"login": "maria"}]
    agent._last_sql = "SELECT id FROM pedidos"
    assert "**Lê de:** `pedidos`" in agent.invoke("/explicar-sql")
    assert "/explicar-sql" in [c[0] for c in agent.completion_catalog().commands]
    assert "bloqueados" in [a[0] for a in agent.completion_catalog().args["/explicar-sql"]]


def test_command_adds_simple_explanation_with_ai(workdir, monkeypatch):
    import langchain_openai
    from tests.fake_llm import ScriptedChatModel

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    model = ScriptedChatModel(script=[AIMessage("Busca os pedidos em aberto do cliente.")])
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: model)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    reply = agent.invoke("/explicar-sql SELECT id FROM pedidos WHERE cpf = '529.982.247-25'")
    assert "**Em palavras simples:** Busca os pedidos em aberto do cliente." in reply
    assert reply.index("Em palavras simples") < reply.index("**Lê de:**")
    sent = model.seen[0][-1].content
    assert "529.982.247-25" not in sent and "[CPF]" in sent  # LGPD também aqui


# ---------------------------- banco de verdade ------------------------------- #
@pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
def test_explain_on_real_database(workdir, no_openai_key):
    cfg = pg_settings()
    db_cfg = db.DbConfig(host=cfg["host"], port=cfg["port"], database=cfg["database"],
                         user=cfg["readonly_user"])
    plan = db.explain_query("SELECT login FROM usuarios WHERE login = :login", db_cfg,
                            {"login": "maria"})
    assert plan["Node Type"] in ("Seq Scan", "Index Scan", "Index Only Scan", "Bitmap Heap Scan")
    with pytest.raises(db.QueryRejected, match="login"):
        db.explain_query("SELECT login FROM usuarios WHERE login = :login", db_cfg)
    with pytest.raises(db.QueryRejected):
        db.explain_query("DELETE FROM usuarios", db_cfg)
    agent = agent_mod.build_agent(AppSettings(
        save_history=False, pg_host=cfg["host"], pg_port=cfg["port"],
        pg_database=cfg["database"], pg_user=cfg["readonly_user"]))
    reply = agent.invoke("/explicar-sql SELECT * FROM usuarios")
    assert "**Plano do banco**" in reply and "usuarios" in reply


# ------------------------------- ação rápida --------------------------------- #
@pytest.fixture
def window():
    from PyQt6.QtWidgets import QApplication

    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    app = QApplication.instance() or QApplication([])  # guardar: senão o Qt aborta
    app.setQuitOnLastWindowClosed(False)
    window = ChatWindow(EchoAgent())
    window.sent = []
    window._request.disconnect()
    window._request.connect(lambda text, images: window.sent.append(text))
    yield window
    window.shutdown()
    window.deleteLater()


def test_explain_quick_action(window):
    from tests.test_round22 import actions_of, respond

    table = "| login |\n|---|\n| maria |"
    actions_of(respond(window, "/sql SELECT login FROM usuarios", table))["🔍 Explicar"].click()
    assert window.sent[-1] == "/explicar-sql"
    window._busy = False
    actions_of(respond(window, "/rodar bloqueados login=maria", table))["🔍 Explicar"].click()
    assert window.sent[-1] == "/explicar-sql bloqueados login=maria"
