"""v0.99.0: escala de plantão (/plantao) e avisos no celular só para quem está de plantão fora do horário."""
from datetime import date, datetime

import pytest

import core.agent as agent_mod
from core import on_call, phone_alerts
from core.config import AppSettings

TODAY = date(2026, 12, 18)  # sexta-feira


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


@pytest.fixture
def store(tmp_path):
    return on_call.Store(local=tmp_path / "escala.json")


@pytest.mark.parametrize("now, inside", [
    (datetime(2026, 12, 18, 9, 0), True), (datetime(2026, 12, 18, 18, 0), False),
    (datetime(2026, 12, 18, 7, 59), False), (datetime(2026, 12, 19, 10, 0), True),  # sábado de manhã
    (datetime(2026, 12, 19, 13, 0), False), (datetime(2026, 12, 20, 10, 0), False),  # domingo
])
def test_business_hours(now, inside):
    assert on_call.within_hours(now, "seg-sex 08:00-18:00; sab 08:00-12:00") is inside


def test_hours_parser_is_forgiving():
    assert on_call.parse_hours("Seg a Sex 8h às 18h")[0][0] == {0, 1, 2, 3, 4}
    assert on_call.parse_hours("sab-seg 09:00-12:00")[0][0] == {5, 6, 0}
    assert on_call.parse_hours("qualquer coisa") == []
    assert not on_call.within_hours(datetime(2026, 12, 18, 10), "")


def test_set_list_and_remove(store):
    assert "**ana** de plantão hoje (sexta, 18/12)" in on_call.command("hoje Ana", store, "joao", today=TODAY)
    on_call.command("24/12 a 26/12 joao", store, "joao", today=TODAY)
    on_call.command("sábado maria", store, "joao", today=TODAY)
    schedule = store.load()
    assert schedule.who(TODAY) == "ana" and schedule.who(date(2026, 12, 25)) == "joao"
    assert schedule.who(date(2026, 12, 19)) == "maria" and schedule.who(date(2026, 12, 26)) == "joao"
    view = on_call.command("", store, "joao", today=TODAY)
    assert "| hoje (sexta, 18/12) | ana |" in view and "| amanhã (sábado, 19/12) | maria |" in view
    assert "| quinta, 24/12 | joao (você) |" in view and "**Toda semana:** sábado: maria." in view
    assert "removida" in on_call.command("remover 25/12", store, "joao", today=TODAY)
    assert store.load().who(date(2026, 12, 25)) == ""
    on_call.command("remover sábado", store, "joao", today=TODAY)
    assert store.load().who(date(2026, 12, 19)) == ""
    assert "**joao** de plantão hoje" in on_call.command("eu", store, "joao", today=TODAY)


def test_bad_input(store):
    assert on_call.command("ontem ana", store, "x", today=TODAY).startswith("Uso:")
    assert "Diga quem" in on_call.command("24/12", store, "x", today=TODAY)
    assert "Período inválido" in on_call.command("24/12 a 20/12 ana", store, "x", today=TODAY)
    assert on_call.command("remover", store, "x", today=TODAY).startswith("Uso:")


def test_year_rollover(store):
    on_call.command("05/01 ana", store, "x", today=TODAY)
    assert store.load().who(date(2027, 1, 5)) == "ana"


def test_phone_allowed():
    schedule = on_call.Schedule({"2026-12-18": "ana"})
    night = datetime(2026, 12, 18, 22, 0)
    hours = on_call.DEFAULT_HOURS
    assert on_call.phone_allowed("monitores", night, hours, schedule, "ana")
    assert not on_call.phone_allowed("monitores", night, hours, schedule, "joao")
    assert not on_call.phone_allowed("equipe", night, hours, schedule, "joao")
    assert on_call.phone_allowed("lembretes", night, hours, schedule, "joao")  # lembrete é pessoal
    assert on_call.phone_allowed("monitores", datetime(2026, 12, 18, 10), hours, schedule, "joao")
    assert on_call.phone_allowed("monitores", datetime(2026, 12, 19, 22), hours, schedule, "joao")  # sem escala


def test_team_folder_and_app_db_storage(tmp_path):
    team = on_call.Store(team_dir=tmp_path / "equipe")
    on_call.command("hoje ana", team, "x", today=TODAY)
    assert (tmp_path / "equipe" / "escala_plantao.json").exists() and "pasta da equipe" in team.where


def test_app_db_storage(app_db):
    store = on_call.Store(db=app_db)
    on_call.command("24/12 ana", store, "maria", today=TODAY)
    assert on_call.Store(db=app_db).load().who(date(2026, 12, 24)) == "ana"
    assert app_db.get_state(on_call.STATE_KEY, analyst="") is not None
    assert app_db.get_state(on_call.STATE_KEY) is None  # não é estado da maria


def test_celular_status_mentions_on_call():
    text = phone_alerts.status(AppSettings(phone_telegram_chat="123"), env={"SUPAUX_TELEGRAM_TOKEN": "t"})
    assert "**Plantão:** fora do horário de atendimento (seg-sex 08:00-18:00)" in text


def test_agent(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "de plantão hoje" in agent.invoke("/plantao hoje ana")
    assert "🚨 **Escala de plantão**" in agent.invoke("/plantao")
    assert (workdir / "data" / "escala_plantao.json").exists()


def test_tray_skips_phone_when_someone_else_is_on_call(app, monkeypatch, tmp_path):
    from gui import tray_app
    from tests.test_v083 import _tray_stub

    monkeypatch.setenv(phone_alerts.TELEGRAM_TOKEN_ENV, "123:abc")
    folder = tmp_path / "equipe"
    on_call.command("hoje ana", on_call.Store(team_dir=folder), "x", today=date.today())
    settings = AppSettings(phone_telegram_chat="123", team_folder=str(folder), business_hours="")
    _, stub, sent, _ = _tray_stub(settings)
    monkeypatch.setattr(tray_app.team, "user_name", lambda: "joao")
    stub.to_phone("monitores", "monitor achou algo")
    stub.to_phone("lembretes", "lembrete do joao")
    assert sent == ["lembrete do joao"]
    stub._on_call_cache = None
    monkeypatch.setattr(tray_app.team, "user_name", lambda: "ana")
    stub.to_phone("monitores", "para a ana")
    assert sent[-1] == "para a ana"
