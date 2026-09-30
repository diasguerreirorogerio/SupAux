import pytest

from tools.database_tools import QueryRejected, QueryResult, validate_select

ALLOWED = [
    "SELECT 1",
    "select * from clientes where id = 5",
    "WITH x AS (SELECT 1 AS a) SELECT a FROM x",
    "SELECT a FROM t UNION SELECT b FROM u",
    "SELECT count(*) FROM pg_stat_activity",
    "SELECT now(), lower(nome) FROM t",
    "select 'delete from x' as texto_com_palavra_proibida",
    "SELECT * FROM t;",
    "SELECT pid FROM pg_stat_activity WHERE pid = ANY(pg_blocking_pids(123))",
]

BLOCKED = [
    "DELETE FROM t",
    "UPDATE t SET a = 1",
    "INSERT INTO t VALUES (1)",
    "DROP TABLE t",
    "TRUNCATE t",
    "CREATE TABLE x (a int)",
    "ALTER TABLE t ADD c int",
    "GRANT ALL ON t TO u",
    "MERGE INTO t USING s ON t.id = s.id WHEN MATCHED THEN DELETE",
    "COPY t TO '/tmp/x'",
    "VACUUM",
    "SET ROLE postgres",
    "BEGIN",
    "CALL proc()",
    "DO $$ BEGIN DELETE FROM t; END $$",
    "EXPLAIN ANALYZE DELETE FROM t",
    "SELECT 1; DELETE FROM t",
    "WITH d AS (DELETE FROM t RETURNING *) SELECT * FROM d",
    "SELECT * INTO nova FROM t",
    "SELECT * FROM t FOR UPDATE",
    "SELECT * FROM t FOR SHARE",
    "SELECT pg_sleep(100)",
    "SELECT pg_terminate_backend(123)",
    "SELECT * FROM dblink('x', 'select 1') AS t(a int)",
    "SELECT set_config('x', 'y', false)",
    "SELECT nextval('seq')",
    "SELECT lo_import('/etc/passwd')",
    "SELECT pg_read_file('/etc/passwd')",
    "",
    "   ",
]


@pytest.mark.parametrize("sql", ALLOWED)
def test_allows_read_only_queries(sql):
    assert validate_select(sql)


@pytest.mark.parametrize("sql", BLOCKED)
def test_blocks_anything_that_is_not_a_plain_select(sql):
    with pytest.raises(QueryRejected):
        validate_select(sql)


def test_markdown_table_escapes_pipes_and_marks_truncation():
    result = QueryResult(["a", "b"], [("x|y", None)], truncated=True)
    md = result.to_markdown()
    assert "x\\|y" in md and "NULL" in md and "truncado" in md
