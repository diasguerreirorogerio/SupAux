"""v0.101.0: visitas presenciais (/visita, /visitas), lembrete antes, tempo no local e relatório."""
from datetime import datetime

import pytest

import core.agent as agent_mod
from core import visits
from core.config import AppSettings
from core.notes import NoteBook

NOW = datetime(2026, 12, 18, 9, 0)


@pytest.fixture
def ctx(tmp_path):
    book = NoteBook(tmp_path / "notas", author="ana")
    book.add("Padaria Silva | cliente desde 2020")
    store = visits.Store(local=tmp_path / "visitas.json")
    reminders = []
    return book, store, reminders


def run(ctx, arg, now=NOW, me="ana"):
    book, store, reminders = ctx
    return visits.command(arg, store, me, book, now=now, add_reminder=lambda at, text: reminders.append((at, text)))


def test_parse_schedule():
    assert visits.parse_schedule("Padaria Silva 22/12 14:00 trocar o servidor", NOW) == \
        ("Padaria Silva", datetime(2026, 12, 22, 14, 0), "trocar o servidor")
    assert visits.parse_schedule("Mercado amanhã às 8h", NOW) == ("Mercado", datetime(2026, 12, 19, 8, 0), "")
    assert visits.parse_schedule("Loja 05/01 10:00", NOW)[1] == datetime(2027, 1, 5, 10, 0)
    assert visits.parse_schedule("sem data", NOW) is None
    assert visits.parse_schedule("Loja 32/12 10:00", NOW) is None


def test_schedule_with_reminder_and_list(ctx):
    reply = run(ctx, "padaria silva 22/12 14:00 trocar o servidor")
    assert reply.startswith("🚗 Visita nº 1 a **Padaria Silva** agendada para **22/12 às 14:00**")
    assert "Lembrete 1h antes (22/12 13:00)" in reply
    assert ctx[2] == [(datetime(2026, 12, 22, 13, 0), "visita a Padaria Silva hoje às 14:00: trocar o servidor")]
    listing = run(ctx, "")
    assert "| 1 | 22/12 às 14:00 | Padaria Silva | ana (você) | trocar o servidor |" in listing
    assert "já passou" in run(ctx, "Padaria Silva 17/12 14:00")
    assert run(ctx, "qualquer coisa").startswith("Uso:")


def test_arrive_leave_note_and_month_time(ctx):
    book, store, _ = ctx
    run(ctx, "Padaria Silva hoje 10:00 servidor")
    assert "Chegada em **Padaria Silva** às 09:55" in run(ctx, "chegar", now=datetime(2026, 12, 18, 9, 55))
    assert "já está numa visita" in run(ctx, "chegar Mercado", now=datetime(2026, 12, 18, 10, 0))
    left = run(ctx, "sair trocado o HD", now=datetime(2026, 12, 18, 12, 10))
    assert "encerrada: **2h15 no local**" in left
    assert "visita presencial: 2h15 no local (09:55 às 12:10), trocado o HD" in book.text("Padaria Silva")
    assert visits.month_seconds(store.load(), "2026-12") == {"Padaria Silva": 135 * 60}
    assert "Nenhuma visita sua em andamento" in run(ctx, "sair")
    assert "**Tempo no local neste mês:** 2h15" in run(ctx, "", now=datetime(2026, 12, 18, 13))


def test_unscheduled_visit_and_other_analyst(ctx):
    _, store, _ = ctx
    run(ctx, "chegar Mercado Sol", now=datetime(2026, 12, 18, 14))
    assert "**Agora:** ana em **Mercado Sol** desde 14:00" in run(ctx, "", now=datetime(2026, 12, 18, 14, 30), me="joao")
    assert "Nenhuma visita sua" in run(ctx, "sair", now=datetime(2026, 12, 18, 15), me="joao")
    run(ctx, "sair", now=datetime(2026, 12, 18, 15))
    assert visits.month_seconds(store.load(), "2026-12") == {"Mercado Sol": 3600}


def test_forgotten_arrival_is_capped(ctx):
    _, store, _ = ctx
    run(ctx, "chegar Padaria Silva", now=datetime(2026, 12, 1, 8))
    assert "limitado a 16 h" in run(ctx, "sair", now=datetime(2026, 12, 3, 8))
    assert visits.month_seconds(store.load(), "2026-12")["Padaria Silva"] == 16 * 3600


def test_cancel_and_ambiguous_arrival(ctx):
    run(ctx, "Padaria Silva hoje 10:00")
    run(ctx, "Mercado Sol hoje 11:00")
    assert "mais de uma visita" in run(ctx, "chegar")
    assert "cancelada" in run(ctx, "cancelar 2")
    assert "Não há visita nº 2" in run(ctx, "cancelar 2")
    assert "Chegada em **Padaria Silva**" in run(ctx, "chegar")


def test_report_and_client_lines(ctx):
    _, store, _ = ctx
    run(ctx, "chegar Padaria Silva", now=datetime(2026, 12, 2, 9))
    run(ctx, "sair", now=datetime(2026, 12, 2, 10, 30))
    run(ctx, "Padaria Silva 22/12 14:00 backup")
    loaded = store.load()
    assert visits.report_lines(loaded, "2026-12")[1] == "**Visitas presenciais:** 1 (1h30 no local): Padaria Silva 1h30"
    assert visits.report_lines(loaded, "2026-11") == []
    line = visits.client_line(loaded, "padaria silva", NOW)
    assert "próxima 22/12 às 14:00 com ana (backup)" in line and "última em 02/12 (1h30 no local)" in line


def test_app_db_storage(app_db):
    store = visits.Store(db=app_db)
    visits.command("Padaria Silva 22/12 14:00", store, "maria", now=NOW)
    assert visits.Store(db=app_db).load()[0].client == "Padaria Silva"


def test_agent_visits_count_in_hours_and_report(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent.invoke("/horas Padaria Silva 2h")
    assert "Lembrete" in agent.invoke("/visita Padaria Silva amanhã 10:00 servidor")
    assert agent.reminders.pending()
    store = agent.visit_store()
    now = datetime.now().replace(second=0, microsecond=0)
    visit = visits.Visit(99, "Padaria Silva", "", "x", arrived=now.replace(hour=0, minute=0).strftime("%Y-%m-%dT%H:%M"),
                         left=now.replace(hour=1, minute=0).strftime("%Y-%m-%dT%H:%M"))
    store.save(store.load() + [visit])
    assert "1h de 2h" in agent.invoke("/horas Padaria Silva")
    assert "🚗 **Visitas:**" in agent.invoke("/cliente Padaria Silva")
    assert "/visitas" in agent.command_names() and "🚗 **Visitas presenciais**" in agent.invoke("/visitas")
