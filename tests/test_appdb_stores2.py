"""Notas de clientes, monitores, atalhos e consultas executadas no banco do SupAux."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from core import aliases, appdb, monitors, notes, query_log
from tests.conftest import pg_settings

needs_pg = pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
NOW = datetime(2026, 11, 4, 10, 0, 0)


def colleague(app_settings, name="joao"):
    db, problem = appdb.open_from_settings(app_settings, analyst=name, machine="PC-02")
    assert db is not None, problem
    return db


# ----------------------------------- notas ----------------------------------- #
@needs_pg
def test_notes_are_shared_between_analysts(app_db, app_settings, tmp_path):
    mine = notes.NoteBook(tmp_path / "n", db=app_db, author="maria")
    assert "compartilhada" in mine.add("Padaria Sol | trocou o certificado", NOW)
    other = colleague(app_settings)
    try:
        theirs = notes.NoteBook(tmp_path / "n", db=other)
        theirs.add("padaria sol | liberou a porta 8080", NOW + timedelta(hours=1))
        title, entries = mine.load("Padaria Sol")
        assert title == "Padaria Sol"  # o nome fica como foi cadastrado pela primeira vez
        assert [t for _, t in entries] == ["trocou o certificado", "liberou a porta 8080 *(joao)*"]
        assert entries[0][0] == "04/11/2026 10:00"
    finally:
        other.close()


@needs_pg
def test_notes_text_catalog_names_and_search(app_db, tmp_path):
    book = notes.NoteBook(tmp_path / "n", db=app_db)
    book.add("Padaria Sol | certificado vencido", NOW)
    book.add("Mercado Lua | impressora fiscal", NOW + timedelta(days=1))
    assert book.keys() == ["mercado_lua", "padaria_sol"]
    assert book.names() == ["Mercado Lua", "Padaria Sol"]
    assert "certificado vencido" in book.text("Padaria Sol")
    assert "certificado vencido" in book.raw_text("padaria_sol")
    cat = book.catalog()
    assert "Mercado Lua" in cat and "Padaria Sol" in cat and "compartilhadas" not in cat.split("|")[0]
    assert book.text("Ninguém") == ""


@needs_pg
def test_notes_keep_validation_messages(app_db, tmp_path):
    book = notes.NoteBook(tmp_path / "n", db=app_db)
    assert book.add("sem barra", NOW).startswith("Uso:")
    assert "inválido" in book.add("!!! | texto", NOW)


@needs_pg
def test_notes_fall_back_to_files_when_down(dead_db, tmp_path):
    book = notes.NoteBook(tmp_path / "n", db=dead_db)
    assert "indisponível" in book.add("Padaria Sol | anotado offline", NOW)
    assert "anotado offline" in book.text("Padaria Sol")


@needs_pg
def test_notes_import_local_and_own_team_files(app_db, tmp_path):
    local, team = tmp_path / "notas", tmp_path / "equipe-notas"
    notes.NoteBook(local, author="maria").add("Padaria Sol | do arquivo local", NOW)
    notes.NoteBook(local, team, author="maria").add("Mercado Lua | da pasta da equipe", NOW)
    notes.NoteBook(local, team, author="joao").add("Mercado Lua | do colega", NOW)
    assert notes.import_notes(app_db, local, team, author="maria") == 2
    book = notes.NoteBook(tmp_path / "vazio", db=app_db)
    assert "do arquivo local" in book.text("Padaria Sol")
    assert "da pasta da equipe" in book.text("Mercado Lua")
    assert "do colega" not in book.text("Mercado Lua")  # cada analista importa o seu
    assert notes.import_notes(app_db, local, team, author="maria") == 0  # nada repete


@needs_pg
def test_notes_command_through_the_agent(app_settings, workdir, no_openai_key):
    from core.agent import HybridAgent

    agent = HybridAgent(app_settings)
    try:
        assert "compartilhada" in agent.invoke("/nota Padaria Sol | certificado trocado")
        assert "certificado trocado" in agent.invoke("/cliente Padaria Sol")
        assert not (workdir / "data" / "notas").exists()
    finally:
        appdb.set_current(None)


# --------------------------------- monitores --------------------------------- #
@needs_pg
def test_monitors_roundtrip_per_analyst(app_db, app_settings):
    store = monitors.MonitorStore(db=app_db)
    assert store.upsert(monitors.Monitor("bloqueios", 5, {"minutos": "5"})) is True
    assert store.upsert(monitors.Monitor("bloqueios", 10)) is False  # substitui
    [m] = store.load()
    assert (m.name, m.interval_min, m.params) == ("bloqueios", 10, {})
    other = colleague(app_settings)
    try:
        assert monitors.MonitorStore(db=other).load() == []
    finally:
        other.close()
    assert store.remove("bloqueios") and not store.remove("bloqueios")


@needs_pg
def test_monitor_update_keeps_state_and_does_not_resurrect(app_db):
    store = monitors.MonitorStore(db=app_db)
    store.upsert(monitors.Monitor("sessoes", 5))
    store.update(monitors.Monitor("sessoes", 5, {}, NOW.isoformat(), 3, "abc", ""))
    [m] = store.load()
    assert (m.last_run, m.last_rows, m.last_signature) == (NOW.isoformat(), 3, "abc")
    store.remove("sessoes")
    store.update(m)
    assert store.load() == []


@needs_pg
def test_monitor_commands_and_due(app_db, monkeypatch):
    store = monitors.MonitorStore(db=app_db)
    queries = {"bloqueios": SimpleNamespace(sql="SELECT 1", params=[], description="", name="bloqueios")}
    assert "bloqueios" in monitors.create(store, "bloqueios 5m", queries)
    assert "bloqueios" in monitors.report(store, "")
    assert store.load()[0].due(NOW)
    assert "parado" in monitors.report(store, "parar bloqueios").lower() or not store.load()


@needs_pg
def test_monitors_file_import(app_db, tmp_path):
    src = tmp_path / "monitores.json"
    monitors.MonitorStore(src).upsert(monitors.Monitor("a", 5))
    monitors.MonitorStore(src).upsert(monitors.Monitor("b", 15, {"x": "1"}))
    assert monitors.import_file(app_db, tmp_path) == 2
    assert [m.name for m in monitors.MonitorStore(db=app_db).load()] == ["a", "b"]
    assert not src.exists()


# ---------------------------------- atalhos ---------------------------------- #
@needs_pg
def test_aliases_in_database(current_db):
    assert "criado" in aliases.add("sl = /rodar sessoes_lentas minutos=5", {"/rodar"})
    assert aliases.load()["/sl"] == ("/rodar sessoes_lentas minutos=5", "local")
    aliases.add("sl = /rodar outra", {"/rodar"})  # substitui
    assert aliases.load()["/sl"][0] == "/rodar outra"
    assert "/sl" in aliases.catalog(aliases.load(), {"/rodar"})
    assert "removido" in aliases.add("remover sl", set())
    assert "/sl" not in aliases.load()
    assert "Não há atalho" in aliases.add("remover sl", set())


@needs_pg
def test_aliases_rules_still_apply(current_db):
    assert "já é um comando" in aliases.add("rodar = /sql x", {"/rodar"})
    assert "si mesmo" in aliases.add("x = /x", set())
    assert aliases.add("lixo", set()).startswith("Uso:")


@needs_pg
def test_team_file_aliases_merge_with_database_ones(current_db, tmp_path):
    team = tmp_path / "atalhos.txt"
    team.write_text("eq = /modelo chamado_resolvido\nsl = /rodar da_equipe\n", encoding="utf-8")
    aliases.add("sl = /rodar meu", set())
    found = aliases.load(aliases.ALIASES_FILE, team)
    assert found["/eq"][1] == "equipe" and found["/sl"] == ("/rodar meu", "local")  # o seu vence


@needs_pg
def test_aliases_file_import(app_db, tmp_path):
    (tmp_path / "atalhos.txt").write_text("a = /ajuda\nb = /fontes\n", encoding="utf-8")
    assert aliases.import_file(app_db, tmp_path) == 2
    assert set(aliases._db_read(aliases.ALIASES_FILE, db=app_db)) == {"a", "b"}


# ------------------------------ consultas executadas ------------------------------ #
def _result(rows=3, truncated=False):
    return SimpleNamespace(rows=[()] * rows, truncated=truncated)


@needs_pg
def test_query_log_personal_and_team_audit(app_db, app_settings):
    log = query_log.QueryLog(db=app_db)
    log.record(source="sql", sql="SELECT  *  FROM usuarios", params={"a": 1}, profile="Produção",
               result=_result(), elapsed_ms=12, now=NOW)
    log.record(source="ia", sql="SELECT 1", params=None, profile="", error="boom", now=NOW + timedelta(minutes=1))
    mine = log.entries()
    assert [e["sql"] for e in mine] == ["SELECT * FROM usuarios", "SELECT 1"]
    assert mine[0]["parametros"] == {"a": "1"} and mine[0]["linhas"] == 3 and mine[0]["quando"] == "04/11/2026 10:00:00"
    other = colleague(app_settings)
    try:
        query_log.QueryLog(db=other).record(source="rodar", sql="SELECT 2", params=None, profile="", now=NOW)
        assert len(log.entries()) == 2  # o histórico pessoal não mistura
        assert len(log.team_entries()) == 3
        text = query_log.report(log, "equipe joao")
        assert "joao" in text and "SELECT 2" in text and "SELECT 1" not in text
    finally:
        other.close()


@needs_pg
def test_query_log_report_commands(app_db):
    log = query_log.QueryLog(db=app_db)
    log.record(source="sql", sql="SELECT 1", params=None, profile="P", result=_result(1), now=NOW)
    assert "SELECT 1" in query_log.report(log, "")
    assert "Consulta nº 1" in query_log.report(log, "1")
    assert "Nenhuma consulta de origem" in query_log.report(log, "ia")


@needs_pg
def test_query_log_disabled_keeps_audit_but_not_personal_history(app_db):
    log = query_log.QueryLog(db=app_db, enabled=False)
    log.record(source="sql", sql="SELECT 9", params=None, profile="", now=NOW)
    assert log.entries() == []
    assert [e["sql"] for e in log.team_entries()] == ["SELECT 9"]
    assert "desligada" in query_log.report(log, "")


@needs_pg
def test_query_log_personal_history_is_bounded(app_db, monkeypatch):
    monkeypatch.setattr(query_log, "MAX_ENTRIES", 3)
    log = query_log.QueryLog(db=app_db)
    for i in range(5):
        log.record(source="sql", sql=f"SELECT {i}", params=None, profile="", now=NOW + timedelta(minutes=i))
    assert [e["sql"] for e in log.entries()] == ["SELECT 2", "SELECT 3", "SELECT 4"]
    assert len(log.team_entries()) == 5  # a auditoria guarda tudo


@needs_pg
def test_query_log_retention_only_touches_own_rows(app_db, app_settings):
    other = colleague(app_settings)
    try:
        mine, theirs = query_log.QueryLog(db=app_db), query_log.QueryLog(db=other)
        old = datetime.now() - timedelta(days=100)
        mine.record(source="sql", sql="velha minha", params=None, profile="", now=old)
        mine.record(source="sql", sql="nova minha", params=None, profile="")
        theirs.record(source="sql", sql="velha dele", params=None, profile="", now=old)
        assert query_log.purge_database(app_db, 30) == 1
        assert query_log.purge_database(app_db, 0) == 0
        assert sorted(e["sql"] for e in mine.team_entries()) == ["nova minha", "velha dele"]
    finally:
        other.close()


@needs_pg
def test_query_log_falls_back_to_file_when_down(dead_db, tmp_path):
    log = query_log.QueryLog(tmp_path / "q.jsonl", db=dead_db)
    log.record(source="sql", sql="SELECT 1", params=None, profile="", now=NOW)
    assert [e["sql"] for e in log.entries()] == ["SELECT 1"]


@needs_pg
def test_query_log_file_import(app_db, tmp_path):
    src = tmp_path / "consultas_executadas.jsonl"
    query_log.QueryLog(src).record(source="ia", sql="SELECT 7", params={"k": "v"}, profile="Prod",
                                   result=_result(2), elapsed_ms=5, now=NOW)
    assert query_log.import_file(app_db, tmp_path) == 1
    [e] = query_log.QueryLog(db=app_db).entries()
    assert (e["sql"], e["origem"], e["parametros"], e["linhas"]) == ("SELECT 7", "ia", {"k": "v"}, 2)
    assert not src.exists()


@needs_pg
def test_agent_records_executed_queries_in_the_database(app_settings, workdir, no_openai_key):
    from core.agent import HybridAgent

    agent = HybridAgent(app_settings)
    try:
        from tools import database_tools

        database_tools.audit_hook(source="sql", sql="SELECT 1", params=None, profile="x")  # como o /sql faz
        assert "SELECT 1" in agent.invoke("/consultas-executadas")
        assert not (workdir / "data" / "consultas_executadas.jsonl").exists()
    finally:
        appdb.set_current(None)
