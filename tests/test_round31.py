"""Sugestão de índice no plano e a IA analisando consultas (ferramenta explicar_consulta)."""
import pytest
from langchain_core.messages import AIMessage

import core.agent as agent_mod
from core import sql_explain as se
from core.config import AppSettings
from tests.conftest import pg_settings
from tools import database_tools as db


# ---------------------------- sugestão de índice ----------------------------- #
@pytest.mark.parametrize("filter_text, expected", [
    ("(status = 'ABERTO'::text)", "idx_pedidos_status ON pedidos (status)"),
    ("((criado_em < (now() - '1 day'::interval)) AND (status = 'ABERTO'::text))",
     "idx_pedidos_status_criado_em ON pedidos (status, criado_em)"),  # igualdade primeiro
    ("(lower(email) = 'x'::text)", "idx_pedidos_lower_email ON pedidos ((LOWER(email)))"),
    ("((login)::text ~~ 'a%'::text)", "idx_pedidos_login ON pedidos (login)"),
    ("(cliente_id = ANY ('{1,2}'::integer[]))", "ON pedidos (cliente_id)"),
    ("((a = 1) AND (b = 2) AND (c = 3) AND (d = 4))", "ON pedidos (a, b, c)"),
])
def test_index_suggestion(filter_text, expected):
    suggestion = se.index_suggestion("pedidos", filter_text)
    assert suggestion.startswith("CREATE INDEX CONCURRENTLY ") and suggestion.endswith(";")
    assert expected in suggestion


@pytest.mark.parametrize("filter_text", [
    "((login)::text ~~ '%silva'::text)",  # LIKE começando com %: índice comum não ajuda
    "(((a + b)) > 5)", "isso não é SQL ((", ""])
def test_no_index_suggestion(filter_text):
    assert se.index_suggestion("pedidos", filter_text) == ""


def test_alert_carries_suggestion():
    plan = {"Node Type": "Seq Scan", "Relation Name": "pedidos", "Plan Rows": 50000,
            "Filter": "(status = 'ABERTO'::text)", "Total Cost": 900}
    (alert,) = se.plan_alerts(plan)
    assert "Sugestão para o DBA avaliar (o SupAux não executa)" in alert
    assert "`CREATE INDEX CONCURRENTLY idx_pedidos_status ON pedidos (status);`" in alert
    small = dict(plan, **{"Plan Rows": 10})
    assert se.plan_alerts(small) == []


# ------------------------ ferramenta da IA ------------------------------------ #
def test_ai_explains_slow_query_with_tool(workdir, monkeypatch):
    import langchain_openai
    from tests.fake_llm import ScriptedChatModel

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    plan = {"Node Type": "Seq Scan", "Relation Name": "pedidos", "Plan Rows": 80000,
            "Filter": "(cpf = '529.982.247-25'::text)", "Total Cost": 1500}
    monkeypatch.setattr(db, "explain_query", lambda sql, cfg, values: plan)
    model = ScriptedChatModel(script=[
        AIMessage("", tool_calls=[{"name": "explicar_consulta", "id": "c1",
                                   "args": {"sql": "SELECT id FROM pedidos WHERE cpf = :cpf"}}]),
        AIMessage("Falta índice na coluna cpf."),
    ])
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: model)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert agent.invoke("por que essa consulta está lenta?") == "Falta índice na coluna cpf."
    tool_result = model.seen[1][-1].content
    assert "**Lê de:** `pedidos`" in tool_result and "Leitura completa" in tool_result
    assert "529.982.247-25" not in tool_result and "[CPF]" in tool_result  # LGPD


def test_ai_tool_blocks_writes_and_unknown_profile(workdir, monkeypatch):
    import langchain_openai
    from tests.fake_llm import ScriptedChatModel

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    model = ScriptedChatModel(script=[
        AIMessage("", tool_calls=[{"name": "explicar_consulta", "id": "c1",
                                   "args": {"sql": "DROP TABLE pedidos"}}]),
        AIMessage("", tool_calls=[{"name": "explicar_consulta", "id": "c2",
                                   "args": {"sql": "SELECT 1", "perfil": "naoexiste"}}]),
        AIMessage("ok"),
    ])
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: model)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent.invoke("analisa isso")
    assert model.seen[1][-1].content.startswith("⛔ Consulta bloqueada")
    assert "naoexiste" in model.seen[2][-1].content


@pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
def test_tool_on_real_database(workdir, monkeypatch):
    import langchain_openai
    from tests.fake_llm import ScriptedChatModel

    cfg = pg_settings()
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    model = ScriptedChatModel(script=[
        AIMessage("", tool_calls=[{"name": "explicar_consulta", "id": "c1",
                                   "args": {"sql": "SELECT login FROM usuarios"}}]),
        AIMessage("ok"),
    ])
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: model)
    agent = agent_mod.build_agent(AppSettings(
        save_history=False, pg_host=cfg["host"], pg_port=cfg["port"],
        pg_database=cfg["database"], pg_user=cfg["readonly_user"]))
    agent.invoke("o que essa consulta faz?")
    assert "**Plano do banco**" in model.seen[1][-1].content
