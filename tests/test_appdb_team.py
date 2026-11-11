"""Caixa de entrada e painel da equipe no banco do SupAux."""
from datetime import datetime, timedelta

import pytest

from core import appdb, handoff, notes, query_log, team_panel
from tests.conftest import pg_settings

needs_pg = pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
NOW = datetime(2026, 11, 4, 10, 0, 0)


def as_user(app_settings, name):
    db, problem = appdb.open_from_settings(app_settings, analyst=name, machine="PC")
    assert db is not None, problem
    return db


@needs_pg
def test_attendance_goes_through_the_database(current_db, app_settings):
    handoff.send(None, "maria", "joao", handoff.KIND_ATTENDANCE, "cliente aguarda retorno", now=NOW)
    joao = as_user(app_settings, "joao")
    try:
        appdb.set_current(joao)
        [item] = handoff.pending(None, "joao")
        assert (item.sender, item.kind, item.text, item.when) == ("maria", "atendimento", "cliente aguarda retorno",
                                                                  "04/11/2026 10:00")
        assert "maria" in handoff.notice([item])
        assert handoff.pending(None, "maria") == []  # só chega para quem é o destinatário
        assert "cliente aguarda retorno" in handoff.inbox_report(None, "joao", "1")
        assert handoff.pending(None, "joao") == []  # marcado como lido
    finally:
        appdb.set_current(None)
        joao.close()


@needs_pg
def test_reminder_for_colleague_carries_the_due_time(current_db):
    due = NOW + timedelta(hours=3)
    handoff.send(None, "maria", "maria", handoff.KIND_REMINDER, "ligar (de maria)", due=due, now=NOW)
    [item] = handoff.pending(None, "maria")
    assert item.kind == handoff.KIND_REMINDER and item.due_dt == due


@needs_pg
def test_inbox_list_and_clear(current_db):
    for i in range(3):
        handoff.send(None, "joao", "maria", handoff.KIND_ATTENDANCE, f"item {i}", now=NOW + timedelta(minutes=i))
    text = handoff.inbox_report(None, "maria")
    assert "3 não lido" in text and text.index("item 2") < text.index("item 0")  # mais recentes primeiro
    assert "3 item(ns)" in handoff.inbox_report(None, "maria", "limpar")
    assert "Nada novo" in handoff.inbox_report(None, "maria")


@needs_pg
def test_known_analysts_come_from_the_database(current_db):
    current_db.set_state("versao_vista", "0.72.0")
    handoff.send(None, "maria", "joao", handoff.KIND_ATTENDANCE, "oi", now=NOW)
    assert {"maria", "joao"} <= handoff.known_analysts(None)


@needs_pg
def test_files_left_in_the_team_folder_are_imported(current_db, tmp_path):
    appdb.set_current(None)
    handoff.send(tmp_path, "joao", "maria", handoff.KIND_ATTENDANCE, "deixado em arquivo", now=NOW)
    appdb.set_current(current_db)
    assert [i.text for i in handoff.pending(tmp_path, "maria")] == ["deixado em arquivo"]  # visível antes de importar
    assert handoff.import_inbox(current_db, tmp_path, "maria") == 1
    assert list((tmp_path / "caixa" / "maria").glob("*.json")) == []
    [item] = handoff.pending(tmp_path, "maria")
    assert item.id is not None and item.text == "deixado em arquivo"


def test_send_without_database_or_folder_fails_cleanly():
    with pytest.raises(OSError):
        handoff.send(None, "a", "b", handoff.KIND_ATTENDANCE, "x")
    assert "não está configurada" in handoff.inbox_report(None, "a")


@needs_pg
def test_team_panel_reads_notes_and_queries_from_the_database(app_db, app_settings):
    other = as_user(app_settings, "joao")
    try:
        notes.NoteBook(db=app_db).add("Padaria Sol | certificado", datetime.now())
        notes.NoteBook(db=other).add("Padaria Sol | porta 8080", datetime.now())
        log = query_log.QueryLog(db=app_db)
        log.record(source="ia", sql="SELECT 1", params=None, profile="Prod", elapsed_ms=2500)
        query_log.QueryLog(db=other).record(source="sql", sql="SELECT 2", params=None, profile="Prod", error="boom")
        text, table = team_panel.build(log, None, 7, "7 dias")
        assert "**2** nota(s)" in text and "**2** consulta(s)" in text and "do banco do SupAux" in text
        assert {r[0] for r in table.rows} == {"maria", "joao"}
        assert "Padaria Sol" in text and "boom" in text
    finally:
        other.close()


@needs_pg
def test_agent_passes_attendance_without_a_team_folder(app_settings, workdir, no_openai_key):
    from core.agent import HybridAgent

    agent = HybridAgent(app_settings)
    try:
        out = agent.invoke("/passar joao cliente aguarda retorno até 17h")
        assert "enviado para **joao**" in out
        out = agent.invoke("/lembrar-para joao 15h retornar ao cliente")
        assert "Lembrete enviado" in out
        assert agent.appdb.scalar("SELECT count(*) FROM caixa WHERE destinatario = 'joao'") == 2
        assert "Painel da equipe" in agent.invoke("/painel-equipe semana")
        assert "Escolha um colega" in agent.invoke(f"/passar {__import__('core.team', fromlist=['x']).user_name()} x")
    finally:
        appdb.set_current(None)
