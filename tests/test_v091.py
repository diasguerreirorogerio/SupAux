"""v0.91.0: prazo de atendimento por cliente (/prazo) e o aviso perto de estourar."""
from datetime import datetime, timedelta

import pytest

import core.agent as agent_mod
from core import deadlines, report
from core.config import AppSettings
from core.notes import NoteBook

NOW = datetime(2026, 12, 18, 10, 0, 0)


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


def _book(tmp_path, notes):
    book = NoteBook(tmp_path / "notas", author="ana")
    for i, (client, text) in enumerate(notes):
        book.add(f"{client} | {text}", now=datetime(2026, 1, 1, 8, i))
    return book


def _stamp(when: datetime) -> str:
    return when.strftime("%d/%m/%Y %H:%M:%S")


# ------------------------------- tempo e notas ------------------------------- #
@pytest.mark.parametrize("text, expected", [
    ("30 min", 30), ("30min", 30), ("45", 45), ("1h30", 90), ("1h 30 min", 90), ("2h", 120),
    ("2 horas", 120), ("0", None), ("25h", None), ("amanhã", None), ("", None),
])
def test_parse_duration(text, expected):
    assert deadlines.parse_duration(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("prazo: 30 min", 30), ("prazo de atendimento 1h30", 90), ("Prazo 2h, cliente exigente", 120),
    ("prazo: padrão", 0), ("prazo: geral", 0), ("ligou às 10h", None),
    ("prazo de entrega do certificado 3 dias", None),  # não é tempo de atendimento
])
def test_parse_note(text, expected):
    assert deadlines.parse_note(text) == expected


def test_describe():
    assert [deadlines.describe(m) for m in (15, 60, 90, 125)] == ["15 min", "1h", "1h30", "2h05"]


def test_newest_note_wins_and_default_removes(tmp_path):
    book = _book(tmp_path, [
        ("Padaria Silva", "prazo: 30 min"),
        ("Mercado Sol", "prazo: 2h"),
        ("Padaria Silva", "prazo: 1h"),
        ("Padaria Silva", "ligou reclamando da impressora"),
        ("Mercado Sol", "prazo: padrão"),
        ("Loja Sem Prazo", "certificado: vence 01/01/2027"),
    ])
    assert deadlines.client_deadline(book, "Padaria Silva").minutes == 60
    assert deadlines.client_deadline(book, "Mercado Sol") is None
    assert deadlines.goals_by_client(book) == {"Padaria Silva": 60}


def test_effective_uses_the_client_only_when_one_is_cited(tmp_path):
    book = _book(tmp_path, [("Padaria Silva", "prazo: 30 min"), ("Mercado Sol", "prazo: 2h")])
    known = book.names()
    assert deadlines.effective("a padaria silva não emite nota", book, known, 20) == (30, "Padaria Silva")
    assert deadlines.effective("erro na impressora", book, known, 20) == (20, "")
    assert deadlines.effective("padaria silva e mercado sol", book, known, 20) == (20, "")
    assert deadlines.effective("", book, known, 0) == (0, "")


# --------------------------------- comando ---------------------------------- #
def test_command_add_show_list_and_default(tmp_path):
    book = NoteBook(tmp_path / "notas", author="ana")
    assert "Nenhum cliente com prazo próprio" in deadlines.command("", book, 20)
    text = deadlines.command("Padaria Silva 1h30", book, 20)
    assert "1h30" in text and "Padaria Silva" in text
    assert deadlines.client_deadline(book, "Padaria Silva").minutes == 90
    assert "1h30" in deadlines.command("Padaria Silva", book, 20)
    deadlines.command("Mercado Sol 15 min", book, 20)
    listed = deadlines.command("", book, 20)
    assert listed.index("Mercado Sol") < listed.index("Padaria Silva") and "meta geral de 20 min" in listed
    assert "volta para a meta geral" in deadlines.command("Padaria Silva padrão", book, 20)
    assert deadlines.client_deadline(book, "Padaria Silva") is None
    assert "não tem prazo próprio" in deadlines.command("Padaria Silva", book, 20)
    assert "Diga de qual cliente" in deadlines.command("30 min", book, 20)


# ---------------------------------- aviso ----------------------------------- #
def test_warner_near_then_over_once_each():
    warner = deadlines.Warner()
    assert warner.check("c1", 20 * 60, 30, "Padaria Silva") == []
    near = warner.check("c1", 25 * 60, 30, "Padaria Silva")
    assert len(near) == 1 and "perto do prazo de 30 min" in near[0] and "faltam 5 min" in near[0]
    assert warner.check("c1", 26 * 60, 30, "Padaria Silva") == []
    over = warner.check("c1", 31 * 60, 30, "Padaria Silva")
    assert len(over) == 1 and "passou do prazo de 30 min" in over[0] and "Padaria Silva" in over[0]
    assert warner.check("c1", 40 * 60, 30, "Padaria Silva") == []
    # outro atendimento começa do zero; meta geral usa outro texto
    assert "passou da meta de 20 min" in warner.check("c2", 21 * 60, 20, "")[0]


def test_warner_respects_percent_done_and_no_goal():
    warner = deadlines.Warner()
    assert warner.check("c1", 25 * 60, 30, "", percent=0) == []
    assert warner.check("c1", 25 * 60, 0, "") == []
    assert warner.check("c1", 25 * 60, 30, "", percent=90) == []
    warner.done("c1")
    assert warner.check("c1", 60 * 60, 30, "") == []


def test_alert_first_line_stands_alone():
    """O celular recebe só a primeira linha."""
    text = deadlines.Warner().check("c", 31 * 60, 30, "Padaria Silva")[0]
    assert "\n" not in text and text.startswith("⚠")


# --------------------------------- relatório -------------------------------- #
def _conversation(folder, name, start, minutes, said):
    folder.mkdir(parents=True, exist_ok=True)
    end = start + timedelta(minutes=minutes)
    (folder / name).write_text(
        f"### Usuário — {_stamp(start)}\n\n{said}\n\n### SupAux — {_stamp(end)}\n\nok\n", encoding="utf-8")


def test_report_deadline_line(tmp_path):
    folder = tmp_path / "conversas"
    _conversation(folder, "2026-12-01-a.md", datetime(2026, 12, 1, 9), 10, "padaria silva sem imprimir")
    _conversation(folder, "2026-12-02-b.md", datetime(2026, 12, 2, 9), 25, "padaria silva de novo")
    _conversation(folder, "2026-12-03-c.md", datetime(2026, 12, 3, 9), 28, "outro cliente qualquer")
    paths = sorted(folder.glob("*.md"))
    assert report.deadline_line(paths, {"Padaria Silva": 15}) == "1 de 2 (50%) dentro do prazo próprio do cliente"
    assert report.deadline_line(paths, {}) == ""
    text = report.monthly_report("2026-12", folder, feedback_file=tmp_path / "f", usage_file=tmp_path / "u",
                                 client_goals={"Padaria Silva": 15})
    assert "| Prazo por cliente | 1 de 2 (50%)" in text
    assert "Prazo por cliente" not in report.monthly_report("2026-12", folder, feedback_file=tmp_path / "f",
                                                            usage_file=tmp_path / "u")


# ---------------------------------- no app ---------------------------------- #
def test_agent_header_close_and_alerts(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False, attendance_goal_minutes=60,
                                              satisfaction_survey=False))
    assert "/prazo" in agent.command_names()
    assert "Nenhum cliente com prazo próprio" in agent.invoke("/prazo")
    agent.invoke("/prazo Padaria Silva 30 min")
    assert "30 min" in agent.invoke("/prazo")
    start = datetime.now() - timedelta(minutes=26)
    agent.transcript[:] = [(_stamp(start), "Usuário", "a Padaria Silva não imprime"),
                           (_stamp(start + timedelta(minutes=25)), "SupAux", "veja o spooler")]
    assert agent.attendance_deadline() == (30, "Padaria Silva")
    assert "/ prazo Padaria Silva 30 min" in agent.status()[0]
    alerts = agent.run_due_monitors()
    assert len(alerts) == 1 and "perto do prazo de 30 min" in alerts[0]
    assert agent.run_due_monitors() == []
    later = datetime.now() + timedelta(minutes=10)  # parado há 11 min: o relógio continua
    assert any("passou do prazo" in a for a in agent._deadline_alerts(later))
    closed = agent.invoke("/encerrar")
    assert "dentro do prazo de Padaria Silva (30 min)" in closed


def test_agent_general_goal_when_no_client(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False, attendance_goal_minutes=20))
    start = datetime.now() - timedelta(minutes=30)
    agent.transcript[:] = [(_stamp(start), "Usuário", "erro na impressora"),
                           (_stamp(start + timedelta(minutes=25)), "SupAux", "veja o spooler")]
    assert agent.attendance_deadline() == (20, "")
    assert "⚠ meta 20 min" in agent.status()[0]
    assert "passou da meta de 20 min" in agent.run_due_monitors()[0]


def test_agent_no_alert_when_disabled_or_idle(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False, attendance_goal_minutes=20,
                                              deadline_warn_percent=0))
    start = datetime.now() - timedelta(minutes=30)
    agent.transcript[:] = [(_stamp(start), "Usuário", "erro na impressora")]
    assert agent.run_due_monitors() == []
    agent.settings.deadline_warn_percent = 80
    old = datetime.now() - timedelta(hours=3)  # esquecida aberta: pausa longa não conta
    agent.transcript[:] = [(_stamp(old), "Usuário", "erro"), (_stamp(old + timedelta(minutes=5)), "SupAux", "ok")]
    assert agent.run_due_monitors() == []


def test_running_seconds_keeps_counting_until_idle(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent.transcript[:] = [(_stamp(NOW), "Usuário", "erro"), (_stamp(NOW + timedelta(minutes=5)), "SupAux", "ok")]
    assert agent.running_seconds(NOW + timedelta(minutes=15)) == 15 * 60
    assert agent.running_seconds(NOW + timedelta(minutes=50)) == 5 * 60
    agent.transcript[:] = [(_stamp(NOW), "Usuário", "/prazo")]
    assert agent.running_seconds(NOW + timedelta(minutes=5)) == 0


def test_settings_dialog_warn_percent(app):
    from gui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(AppSettings(deadline_warn_percent=80))
    try:
        assert dialog.result_settings().deadline_warn_percent == 80
        dialog.deadline_warn.setValue(0)
        assert dialog.result_settings().deadline_warn_percent == 0
    finally:
        dialog.deleteLater()
