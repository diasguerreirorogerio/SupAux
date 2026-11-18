"""v0.78.0: /tabela sugere nomes parecidos, /sql! repete, /rodar mostra parâmetros, dica de truncamento."""
import pytest

from core.config import AppSettings
from tests.conftest import pg_settings
from tools import database_tools as db

needs_pg = pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
PG = pg_settings()


def agent_for(**kw):
    from core.agent import HybridAgent

    if PG:  # aponta o banco do cliente de teste
        kw.setdefault("pg_host", PG["host"])
        kw.setdefault("pg_port", PG["port"])
        kw.setdefault("pg_database", PG["database"])
        kw.setdefault("pg_user", PG["readonly_user"])
    return HybridAgent(AppSettings(**kw))


# --------------------------- /tabela: sugestão de nome --------------------------- #
def test_table_usage_without_db(workdir, no_openai_key):
    from core.agent import HybridAgent

    assert "Uso: `/tabela <nome>`" in HybridAgent(AppSettings()).invoke("/tabela")


@needs_pg
def test_tabela_suggests_similar_names(workdir, no_openai_key):
    agent = agent_for()
    assert "bloqueado_ate" in agent.invoke("/tabela usuarios")  # existe: mostra as colunas
    out = agent.invoke("/tabela usuario")  # erro de digitação
    assert "Não encontrei a tabela `usuario`" in out and "`usuarios`" in out


@needs_pg
def test_tabela_unknown_without_match(workdir, no_openai_key):
    out = agent_for().invoke("/tabela xptotabela")
    assert "Não encontrei" in out and "/tabelas" in out


@needs_pg
def test_table_names_helper(workdir):
    names = db.table_names(db.DbConfig(PG["host"], PG["port"], PG["database"], PG["readonly_user"]))
    assert "usuarios" in names and names == sorted(names)


# --------------------------------- /sql! repeat --------------------------------- #
def test_sql_repeat_without_history(workdir, no_openai_key):
    from core.agent import HybridAgent

    assert "Nenhum `/sql` executado" in HybridAgent(AppSettings()).invoke("/sql!")


def test_sql_usage_mentions_repeat(workdir, no_openai_key):
    from core.agent import HybridAgent

    assert "/sql!" in HybridAgent(AppSettings()).invoke("/sql")


@needs_pg
def test_sql_repeat_reruns_last_query(workdir, no_openai_key):
    agent = agent_for()
    agent.invoke("/sql SELECT login FROM usuarios ORDER BY id")
    out = agent.invoke("/sql!")
    assert "maria" in out and "joao" in out
    assert agent._last_sql == "SELECT login FROM usuarios ORDER BY id"


# ------------------------- /rodar: parâmetros que faltam ------------------------- #
@needs_pg
def test_rodar_lists_missing_parameters(workdir, no_openai_key):
    queries = workdir / "data" / "consultas"
    queries.mkdir(parents=True)
    (queries / "por_login.sql").write_text(
        "-- Usuário pelo login\nSELECT * FROM usuarios WHERE login = :login\n", encoding="utf-8")
    agent = agent_for()
    out = agent.invoke("/rodar por_login")
    assert "precisa de: `login`" in out and "`/rodar por_login login=…`" in out
    assert "Usuário pelo login" in out
    assert "maria" in agent.invoke("/rodar por_login login=maria")


# ------------------------------ dica de truncamento ------------------------------ #
@needs_pg
def test_truncation_hint(workdir, no_openai_key):
    agent = agent_for(pg_max_rows=1)
    out = agent.invoke("/sql SELECT login FROM usuarios")
    assert "resultado truncado" in out and "Mostrando o limite de 1 linhas" in out and "/exportar" in out
    full = agent.invoke("/sql SELECT login FROM usuarios WHERE login = 'maria'")
    assert "Mostrando o limite" not in full
