"""/onde-esta: em que tabelas e colunas do banco aparece um valor."""
import re

import pytest

import core.agent as agent_mod
from core import value_search as vs
from core.config import AppSettings
from tests.conftest import pg_settings
from tools import database_tools as db

R = db.QueryResult
COLS = R(["table_schema", "table_name", "column_name", "data_type", "linhas"], [
    ("public", "clientes", "id", "integer", 1000),
    ("public", "clientes", "codigo", "character varying", 1000),
    ("public", "clientes", "criado_em", "date", 1000),
    ("vendas", "pedidos", "numero", "bigint", 50),
    ("vendas", "pedidos", "obs", "text", 50),
    ("public", "log_gigante", "mensagem", "text", 9_000_000),
    ("public", "chaves", "token", "uuid", -1),
], False)


def test_candidate_tables_by_value_type():
    text = {t.label: t.columns for t in vs.candidate_tables(COLS, "ABC-1")}
    assert text == {"clientes": ["codigo"], "vendas.pedidos": ["obs"], "log_gigante": ["mensagem"]}
    number = {t.label: t.columns for t in vs.candidate_tables(COLS, "123")}
    assert number["clientes"] == ["id", "codigo"] and number["vendas.pedidos"] == ["numero", "obs"]
    uid = {t.label for t in vs.candidate_tables(COLS, "0b8e7a52-1c1e-4f43-9d55-0a5f0d6c2b11")}
    assert "chaves" in uid
    only = vs.candidate_tables(COLS, "ABC-1", schema="VENDAS")
    assert [t.label for t in only] == ["vendas.pedidos"]


def test_count_sql_quotes_identifiers_and_validates():
    table = vs.Table('esq"uisito', "tab ela", 10, ["col", 'c"x'])
    sql = vs.count_sql(table)
    assert '"esq""uisito"."tab ela"' in sql and '"c""x"::text = :valor' in sql
    db.validate_select(sql)


def fake_runner(counts, fail=(), calls=None):
    def run(sql, cfg, params=None):
        if sql == vs.COLUMNS_SQL:
            return COLS
        if calls is not None:
            calls.append(params)
        for name in fail:
            if f'"{name}"' in sql:
                raise RuntimeError("permission denied for table " + name)
        cols = re.findall(r'AS "([^"]+)"', sql)
        table = re.search(r'FROM "[^"]+"\."([^"]+)"', sql).group(1)
        return R(cols, [tuple(counts.get((table, c), 0) for c in cols)], False)
    return run


def test_search_finds_and_skips_big_tables():
    calls = []
    result = vs.search("123", None, runner=fake_runner(
        {("clientes", "id"): 1, ("pedidos", "obs"): 3}, calls=calls))
    assert [(t.label, c, n) for t, c, n in result.matches] == [
        ("clientes", "id", 1), ("vendas.pedidos", "obs", 3)]
    assert [t.label for t in result.skipped_big] == ["log_gigante"]
    assert result.searched == 2 and calls == [{"valor": "123"}] * 2  # valor sempre como parâmetro
    text = vs.report("123", result)
    assert "| `clientes` | `id` | 1 |" in text and "| `vendas.pedidos` | `obs` | 3 |" in text
    assert "`log_gigante`" in text and "500.000" in text
    suggestion = re.search(r"`/sql (.+?)`", text).group(1)
    db.validate_select(suggestion)
    assert """WHERE "id"::text = '123' LIMIT 20""" in suggestion


def test_search_errors_budget_and_cancel():
    result = vs.search("x", None, runner=fake_runner({}, fail=["clientes"]))
    assert result.errors == ["clientes: permission denied for table clientes"]
    assert "Nenhuma ocorrência exata em 1 tabela(s)" in vs.report("x", result)

    ticks = iter([0, 0, 999, 999])
    result = vs.search("x", None, runner=fake_runner({}), clock=lambda: next(ticks))
    assert result.searched == 1 and "tempo limite" in result.stopped
    assert "⚠ Parou antes do fim" in vs.report("x", result)

    result = vs.search("x", None, runner=fake_runner({}), cancelled=lambda: True)
    assert result.searched == 0 and result.stopped == "busca interrompida"


def test_search_limits_number_of_tables(monkeypatch):
    monkeypatch.setattr(vs, "MAX_TABLES", 1)
    result = vs.search("x", None, runner=fake_runner({}))
    assert result.searched == 1 and "só as primeiras 1 de 2" in result.stopped


def test_quote_in_value_is_safe():
    result = vs.SearchResult(matches=[(vs.Table("public", "t", 1, ["c"]), "c", 1)], searched=1)
    suggestion = re.search(r"`/sql (.+?)`", vs.report("O'Brien", result)).group(1)
    assert "'O''Brien'" in suggestion
    db.validate_select(suggestion)


# ---------------------------------- comando ---------------------------------- #
def test_command_usage_and_offline(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert agent.invoke("/onde-esta").startswith("Uso: `/onde-esta")
    assert agent.invoke("/onde-esta 123").startswith("⚠ Banco indisponível")
    assert "/onde-esta" in [c[0] for c in agent.completion_catalog().commands]


def test_command_parses_quotes_and_schema(workdir, no_openai_key, monkeypatch):
    seen = []
    monkeypatch.setattr(vs, "search", lambda value, cfg, schema, **kw: seen.append(
        (value, schema)) or vs.SearchResult())
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent.invoke('/onde-esta "Maria Silva" schema=vendas')
    agent.invoke("/onde-esta ABC-1")
    assert seen == [("Maria Silva", "vendas"), ("ABC-1", "")]


@pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
def test_command_on_real_database(workdir, no_openai_key):
    cfg = pg_settings()
    agent = agent_mod.build_agent(AppSettings(
        save_history=False, pg_host=cfg["host"], pg_port=cfg["port"],
        pg_database=cfg["database"], pg_user=cfg["readonly_user"]))
    reply = agent.invoke("/onde-esta maria")
    assert "| `usuarios` | `login` | 1 |" in reply
    suggestion = re.search(r"`(/sql .+?)`", reply).group(1)
    assert "maria" in agent.invoke(suggestion)  # a sugestão roda de verdade
    assert "Nenhuma ocorrência" in agent.invoke("/onde-esta ninguem-aqui")
