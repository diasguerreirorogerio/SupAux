from pathlib import Path

import pytest

from tests.conftest import pg_settings
from tools import database_tools as db
from tools import saved_queries as sq

EXAMPLES = Path(__file__).resolve().parent.parent / "data" / "consultas"


@pytest.fixture
def queries_dir(tmp_path):
    (tmp_path / "usuario.sql").write_text(
        "-- Situação de login de um usuário\n"
        "SELECT login, bloqueado_ate FROM usuarios WHERE login = :login AND login LIKE 'm%'",
        encoding="utf-8")
    (tmp_path / "perigosa.sql").write_text("DELETE FROM usuarios", encoding="utf-8")
    (tmp_path / "quebrada.sql").write_text("SELEC nada", encoding="utf-8")
    return tmp_path


def test_catalog_ignores_invalid_or_dangerous_files(queries_dir):
    queries = sq.load_saved_queries(queries_dir)
    assert list(queries) == ["usuario"]
    q = queries["usuario"]
    assert q.description == "Situação de login de um usuário" and q.params == ["login"]
    assert "/rodar usuario login=…" in sq.format_catalog(queries)


def test_example_queries_shipped_with_the_app_are_valid():
    queries = sq.load_saved_queries(EXAMPLES)
    assert {"sessoes_lentas", "bloqueios", "sessoes_do_usuario"} <= set(queries)
    assert queries["sessoes_lentas"].params == ["minutos"]
    assert all(q.description for q in queries.values())


def test_parse_run_args_supports_quotes():
    assert sq.parse_run_args('usuario login="maria silva" x=1') == (
        "usuario", {"login": "maria silva", "x": "1"})
    with pytest.raises(db.QueryRejected):
        sq.parse_run_args("usuario semigual")
    with pytest.raises(db.QueryRejected):
        sq.parse_run_args("")


def test_named_parameters_are_bound_not_interpolated():
    sql, params = db._bind_named(
        "SELECT * FROM t WHERE a = :a AND b LIKE 'x%' AND c = :a::int", {"a": "1' OR '1'='1"})
    assert "%(a)s" in sql and "1' OR" not in sql      # valor nunca entra no texto do SQL
    assert "'x%%'" in sql                               # % literal escapado para o psycopg
    assert params == {"a": "1' OR '1'='1"}
    with pytest.raises(db.QueryRejected, match="informe"):
        db._bind_named("SELECT :a, :b", {"a": 1})
    with pytest.raises(db.QueryRejected):
        db._bind_named("DELETE FROM t WHERE id = :id", {"id": 1})


def test_unknown_query_name(queries_dir):
    with pytest.raises(db.QueryRejected, match="não encontrada"):
        sq.run_saved("nao_existe", {}, db.DbConfig("h", 1, "d", "u"),
                     sq.load_saved_queries(queries_dir))


PG = pg_settings()


@pytest.mark.skipif(PG is None, reason="SUPAUX_TEST_PG_HOST não definido")
def test_run_saved_queries_against_postgres(queries_dir):
    cfg = db.DbConfig(PG["host"], PG["port"], PG["database"], PG["readonly_user"])
    mine = sq.load_saved_queries(queries_dir)
    assert sq.run_saved("usuario", {"login": "maria"}, cfg, mine).rows[0][0] == "maria"
    # tentativa de injeção vira só um valor que não existe
    assert sq.run_saved("usuario", {"login": "x' OR '1'='1"}, cfg, mine).rows == []

    examples = sq.load_saved_queries(EXAMPLES)
    for name, q in examples.items():
        values = {p: "0" if p == "minutos" else PG["readonly_user"] for p in q.params}
        sq.run_saved(name, values, cfg, examples)  # todas executam sem erro
