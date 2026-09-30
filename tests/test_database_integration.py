"""Executa contra um PostgreSQL real (CI sobe um serviço; localmente é pulado)."""
import pytest

from core import diagnostics
from core.config import AppSettings
from tests.conftest import pg_settings
from tools.database_tools import (
    DbConfig, DatabaseUnavailable, describe_table, list_tables, run_readonly_query, safe_run,
)

PG = pg_settings()
pytestmark = pytest.mark.skipif(PG is None, reason="SUPAUX_TEST_PG_HOST não definido")


def cfg(user_key="readonly_user", **kw):
    return DbConfig(PG["host"], PG["port"], PG["database"], PG[user_key], **kw)


def test_select_returns_rows():
    result = run_readonly_query("SELECT login FROM usuarios ORDER BY id", cfg())
    assert [r[0] for r in result.rows] == ["maria", "joao"]


def test_schema_helpers():
    assert ("public", "usuarios", "BASE TABLE") in list_tables(cfg()).rows
    assert "bloqueado_ate" in [r[0] for r in describe_table(cfg(), "public.usuarios").rows]


def test_row_limit_truncates():
    result = run_readonly_query("SELECT * FROM usuarios", cfg(max_rows=1))
    assert len(result.rows) == 1 and result.truncated


def test_session_is_read_only_even_for_superuser_calling_a_writing_function():
    out = safe_run(run_readonly_query, "SELECT apagar_usuarios()", cfg("admin_user"))
    assert "read-only transaction" in out
    assert len(run_readonly_query("SELECT * FROM usuarios", cfg()).rows) == 2


def test_statement_timeout():
    out = safe_run(run_readonly_query, "SELECT count(*) FROM generate_series(1, 300000000)",
                   cfg("admin_user", statement_timeout_ms=300))
    assert "timeout" in out


def test_unreachable_server():
    with pytest.raises(DatabaseUnavailable):
        run_readonly_query("SELECT 1", DbConfig("127.0.0.1", 1, "x", "y", connect_timeout_s=2))


def test_diagnostics_warns_about_privileged_user():
    base = dict(pg_host=PG["host"], pg_port=PG["port"], pg_database=PG["database"])
    ok, msg = diagnostics.check_postgres(AppSettings(pg_user=PG["readonly_user"], **base))
    assert ok and "⚠" not in msg
    ok, msg = diagnostics.check_postgres(AppSettings(pg_user=PG["admin_user"], **base))
    assert ok and "superusuário" in msg
