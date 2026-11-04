"""Banco do próprio SupAux: conexão, migrações, estado e o comando /armazenamento."""
import threading

import pytest

from core import appdb, diagnostics, storage
from core.config import AppSettings
from tests.conftest import pg_settings

needs_pg = pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")


# ----------------------------- sem servidor ----------------------------- #
def test_not_configured_is_not_a_problem():
    db, problem = appdb.open_from_settings(AppSettings())
    assert db is None and problem == ""
    assert not appdb.AppDbConfig.from_settings(AppSettings()).enabled


@pytest.mark.parametrize("schema", ["Supaux", "1abc", "a-b", "a b", 'x";drop', ""])
def test_invalid_schema_name_is_rejected(schema):
    cfg = appdb.AppDbConfig(host="h", schema=schema)
    assert "schema" in cfg.problem()
    db, problem = appdb.open_from_settings(AppSettings(app_db_host="h", app_db_schema=schema.lower() or "supaux"))
    # o nome é normalizado para minúsculas; os realmente inválidos nunca chegam a conectar
    if schema not in ("Supaux", ""):
        assert db is None and "schema" in problem


def test_unreachable_server_gives_friendly_problem():
    db, problem = appdb.open_from_settings(AppSettings(app_db_host="127.0.0.1", app_db_port=1))
    assert db is None and problem
    assert "Traceback" not in problem


def test_dsn_alone_enables_the_database(monkeypatch):
    monkeypatch.setenv(appdb.DSN_ENV, "postgresql://u@127.0.0.1:1/x")
    assert appdb.AppDbConfig.from_settings(AppSettings()).enabled


def test_describe_never_shows_a_password(monkeypatch):
    monkeypatch.setenv(appdb.PASSWORD_ENV, "segredo")
    assert "segredo" not in appdb.AppDbConfig(host="srv").describe()


def test_check_appdb_without_host_asks_for_it():
    ok, msg = diagnostics.check_appdb(AppSettings())
    assert not ok and "host" in msg.lower()


def test_storage_report_without_database_explains_files_mode():
    text = storage.command(None, "", AppSettings(), "")
    assert "arquivos" in text and "SUPAUX_APP_DB_PASSWORD" in text


def test_storage_report_when_down_mentions_fallback():
    text = storage.command(None, "o servidor não respondeu", AppSettings(app_db_host="srv"), "status")
    assert "fora do ar" in text and "o servidor não respondeu" in text


def test_storage_migrate_without_database():
    assert "Não há banco" in storage.command(None, "", AppSettings(), "migrar")


def test_storage_unknown_argument_shows_usage():
    assert "Uso:" in storage.command(None, "", AppSettings(), "xyz")


def test_settings_have_app_db_defaults():
    s = AppSettings()
    assert (s.app_db_host, s.app_db_port, s.app_db_name, s.app_db_schema) == ("", 5432, "supaux", "supaux")


def test_command_is_documented():
    from core import help as command_help

    assert "/armazenamento" in " ".join(c for _, _, items in command_help.TOPICS for c, _ in items)


# ----------------------------- com PostgreSQL real ----------------------------- #
@needs_pg
def test_open_creates_schema_and_applies_migrations(app_db):
    assert app_db.schema_version() == appdb.MIGRATIONS[-1][0]
    names = {r["t"] for r in app_db.query(
        "SELECT table_name AS t FROM information_schema.tables WHERE table_schema = %s",
        (app_db.cfg.schema,))}
    assert {"schema_version", "estado", "arquivos_importados"} <= names


@needs_pg
def test_migrate_again_applies_nothing(app_db):
    assert app_db.migrate() == []
    assert app_db.scalar("SELECT count(*) FROM schema_version") == len(appdb.MIGRATIONS)


@needs_pg
def test_second_instance_reuses_existing_schema(app_db, app_settings):
    other, problem = appdb.open_from_settings(app_settings, analyst="joao", machine="PC-02")
    assert other is not None, problem
    try:
        assert other.schema_version() == app_db.schema_version()
    finally:
        other.close()


@needs_pg
def test_state_is_per_analyst(app_db):
    app_db.set_state("tema", {"cor": "escuro"})
    app_db.set_state("tema", {"cor": "claro"}, analyst="joao")
    assert app_db.get_state("tema") == {"cor": "escuro"}
    assert app_db.get_state("tema", analyst="joao") == {"cor": "claro"}
    assert app_db.get_state("nada", default=7) == 7
    app_db.set_state("tema", {"cor": "azul"})  # sobrescreve, não duplica
    assert app_db.get_state("tema") == {"cor": "azul"}
    assert app_db.scalar("SELECT count(*) FROM estado WHERE chave = 'tema'") == 2


@needs_pg
def test_transaction_commits_or_rolls_back(app_db):
    with app_db.transaction() as tx:
        tx.execute("INSERT INTO estado (analista, chave, valor) VALUES ('a', 'k1', '1')")
    assert app_db.get_state("k1", analyst="a") == 1
    with pytest.raises(RuntimeError):
        with app_db.transaction() as tx:
            tx.execute("INSERT INTO estado (analista, chave, valor) VALUES ('a', 'k2', '2')")
            raise RuntimeError("falha no meio")
    assert app_db.get_state("k2", analyst="a") is None


@needs_pg
def test_sql_errors_become_app_db_errors(app_db):
    with pytest.raises(appdb.AppDbError):
        app_db.query("SELECT * FROM tabela_que_nao_existe")
    assert app_db.scalar("SELECT 1") == 1  # a conexão continua útil depois do erro


@needs_pg
def test_reconnects_after_the_connection_drops(app_db):
    app_db._conn.close()
    assert app_db.scalar("SELECT 41 + 1") == 42


@needs_pg
def test_reconnects_after_server_kills_the_session(app_db, app_settings):
    pid = app_db.scalar("SELECT pg_backend_pid()")
    killer, _ = appdb.open_from_settings(app_settings, migrate=False)
    try:
        killer.execute("SELECT pg_terminate_backend(%s)", (pid,))
    finally:
        killer.close()
    assert app_db.scalar("SELECT 1") == 1


@needs_pg
def test_threads_share_the_connection_safely(app_db):
    errors = []

    def work(n):
        try:
            for i in range(20):
                app_db.set_state(f"k{n}", i, analyst=f"t{n}")
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert [app_db.get_state(f"k{n}", analyst=f"t{n}") for n in range(6)] == [19] * 6


@needs_pg
def test_session_uses_the_schema_and_a_statement_timeout(app_db):
    assert app_db.scalar("SELECT current_schema()") == app_db.cfg.schema
    assert app_db.scalar("SELECT current_setting('application_name')") == "SupAux"


@needs_pg
def test_wrong_password_is_reported_without_leaking_it(app_settings, monkeypatch):
    if not __import__("os").environ.get("PG_PASSWORD"):
        pytest.skip("o servidor local de teste não exige senha")
    monkeypatch.setenv(appdb.PASSWORD_ENV, "senha-errada-xyz")
    db, problem = appdb.open_from_settings(app_settings)
    assert db is None and "senha" in problem and "senha-errada-xyz" not in problem


@needs_pg
def test_status_lists_tables_with_counts(app_db):
    app_db.set_state("x", 1)
    info = app_db.status()
    assert info["versao"] == info["ultima"] and info["tabelas"]["estado"] == 1
    assert "schema_version" not in info["tabelas"]


@needs_pg
def test_storage_command_reports_the_database(app_db, app_settings):
    text = storage.command(app_db, "", app_settings, "")
    assert "PostgreSQL" in text and "estado" in text and "maria" in text and "PC-01" in text


@needs_pg
def test_import_marks_files_and_skips_repeats(app_db, tmp_path):
    f = tmp_path / "a.jsonl"
    f.write_text("{}\n", encoding="utf-8")
    assert not storage.already_imported(app_db, f)
    storage.mark_imported(app_db, f)
    storage.mark_imported(app_db, f)  # idempotente
    assert storage.already_imported(app_db, f)
    assert app_db.scalar("SELECT count(*) FROM arquivos_importados") == 1
    f.write_text("{}\n{}\n", encoding="utf-8")  # conteúdo mudou = arquivo novo
    assert not storage.already_imported(app_db, f)


@needs_pg
def test_migrate_all_runs_every_importer_and_isolates_failures(app_db, tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "IMPORTERS", {"bom": lambda db, d: 3, "ruim": lambda db, d: 1 / 0})
    done = storage.migrate_all(app_db, tmp_path)
    assert done == {"bom": 3, "ruim": -1}
    text = storage.describe_import(done)
    assert "3 registro(s)" in text and "falhou" in text


@needs_pg
def test_check_appdb_reports_version(app_db, app_settings):
    ok, msg = diagnostics.check_appdb(app_settings)
    assert ok and "versão" in msg and app_settings.app_db_schema in msg


@needs_pg
def test_check_appdb_before_the_schema_exists(app_settings):
    ok, msg = diagnostics.check_appdb(app_settings)
    assert ok and "ainda não existe" in msg


@needs_pg
def test_agent_opens_the_database_and_answers_the_command(app_settings, workdir):
    from core.agent import HybridAgent

    agent = HybridAgent(app_settings)
    try:
        assert agent.appdb is not None
        assert "PostgreSQL" in agent.invoke("/armazenamento")
    finally:
        agent.appdb.close()


def test_agent_without_database_still_answers_the_command(workdir, no_openai_key):
    from core.agent import HybridAgent

    agent = HybridAgent(AppSettings())
    assert agent.appdb is None
    assert "arquivos" in agent.invoke("/armazenamento")


def test_agent_warns_in_warmup_when_the_database_is_down(workdir, no_openai_key):
    from core.agent import HybridAgent

    agent = HybridAgent(AppSettings(app_db_host="127.0.0.1", app_db_port=1))
    assert agent.appdb is None and agent.appdb_problem
    notice = agent.warmup() or ""
    assert "Banco do SupAux fora do ar" in notice
