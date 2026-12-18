"""v0.84.0: pesquisa de satisfação do cliente (/encerrar, /satisfacao, /relatorio e painel da equipe)."""
import json
from datetime import datetime, timedelta

import pytest

from core import appdb, query_log, report, satisfaction, storage, team_panel
from core.config import AppSettings
from tests.conftest import pg_settings

needs_pg = pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
NOW = datetime(2026, 12, 10, 15, 0, 0)


def agent_for(settings=None):
    from core.agent import HybridAgent

    return HybridAgent(settings or AppSettings())


# --------------------------------- texto e link --------------------------------- #
def test_survey_text_without_and_with_link():
    plain = satisfaction.survey_text()
    assert "De 1 a 5" in plain and "http" not in plain
    text = satisfaction.survey_text("https://forms.exemplo.com/r?a={analista}&c={cliente}&t={atendimento}",
                                    "maria", "Padaria Sol & Cia", "2026-12-10_140000")
    assert "https://forms.exemplo.com/r?a=maria&c=Padaria%20Sol%20%26%20Cia&t=2026-12-10_140000" in text


def test_link_must_be_web_address():
    assert satisfaction.fill_link("javascript:alert(1)") == ""
    assert satisfaction.fill_link("ftp://x") == ""
    assert "http" not in satisfaction.survey_text("forms.exemplo.com")


@pytest.mark.parametrize("arg, expected", [
    ("5", (5, "")), ("4 muito rápido", (4, "muito rápido")), ("3/5 ok", (3, "ok")),
    ("1,  demorou   muito", (1, "demorou muito")), ("0", None), ("6 ótimo", None), ("ótimo", None), ("", None),
])
def test_parse_score(arg, expected):
    assert satisfaction.parse(arg) == expected


# ------------------------------ gravação em arquivo ------------------------------ #
def test_record_and_load_from_file(tmp_path):
    path = tmp_path / "satisfacao.jsonl"
    assert satisfaction.record(5, "rápido", "2026-12-10_140000", "Padaria Sol", path=path, now=NOW)
    assert satisfaction.record(2, "", path=path, now=NOW + timedelta(days=40))
    path.open("a", encoding="utf-8").write("lixo\n" + json.dumps({"nota": 9}) + "\n")
    entries = satisfaction.load(path)
    assert [e["nota"] for e in entries] == [5, 2]  # linhas inválidas são ignoradas
    assert entries[0]["cliente"] == "Padaria Sol" and entries[0]["conversa"] == "2026-12-10_140000"
    with pytest.raises(ValueError):
        satisfaction.record(0, path=path)


def test_average_summary_and_highlight():
    entries = [{"quando": "2026-12-01T10:00:00", "nota": n} for n in (5, 4, 4)]
    assert satisfaction.summary(entries) == "4,3 de 5 (3 respostas)"
    assert satisfaction.summary(entries[:1]) == "5,0 de 5 (1 resposta)"
    assert satisfaction.summary([]) == ""
    assert satisfaction.highlight(entries) == ""
    low = [{"quando": "2026-12-01T10:00:00", "nota": n} for n in (2, 3, 4)]
    assert "😟 A nota média dos clientes ficou em 3,0 de 5" in satisfaction.highlight(low)
    assert satisfaction.highlight(low[:2]) == ""  # poucas respostas: sem alarme


def test_in_period():
    entries = [{"quando": "2026-11-30T10:00:00", "nota": 5}, {"quando": "2026-12-02T10:00:00", "nota": 3}]
    assert satisfaction.in_period(entries, "2026-12") == entries[1:]
    assert satisfaction.in_period(entries, days={"2026-11-30"}) == entries[:1]


def test_report_lists_latest_answers():
    assert "Nenhuma nota" in satisfaction.report([])
    entries = [{"quando": "2026-12-01T10:00:00", "nota": 5, "comentario": "ótimo | rápido", "cliente": "Sol"},
               {"quando": "2026-12-02T10:00:00", "nota": 3, "comentario": "", "cliente": ""}]
    out = satisfaction.report(entries)
    assert "4,0 de 5 (2 respostas)" in out and "5★ 1" in out and "3★ 1" in out
    assert "ótimo \\| rápido" in out  # o | do comentário não quebra a tabela
    assert out.index("2026-12-02") < out.index("2026-12-01")  # mais recente primeiro


# ------------------------------ /encerrar e /satisfacao ------------------------------ #
def test_close_attendance_offers_the_survey(workdir, no_openai_key):
    agent = agent_for(AppSettings(satisfaction_link="https://f.exemplo.com/?c={cliente}"))
    agent._known_clients = lambda: ["Padaria Sol"]
    agent.invoke("padaria sol sem emitir nota")
    stem = agent._history_file.stem
    out = agent.invoke("/encerrar resolvido")
    assert "⭐ **Pesquisa de satisfação**" in out and "> Olá!" in out
    assert "https://f.exemplo.com/?c=Padaria%20Sol" in out and "/satisfacao <1 a 5>" in out
    assert agent._last_closed == (stem, "Padaria Sol")

    answer = agent.invoke("/satisfacao 5 resolveu rápido")
    assert "Nota 5 de 5 de **Padaria Sol** registrada com o comentário" in answer
    saved = satisfaction.load()
    assert saved[-1]["nota"] == 5 and saved[-1]["conversa"] == stem and saved[-1]["cliente"] == "Padaria Sol"
    assert "5,0 de 5 (1 resposta)" in agent.invoke("/satisfacao")


def test_close_attendance_survey_can_be_turned_off(workdir, no_openai_key):
    agent = agent_for(AppSettings(satisfaction_survey=False))
    agent.invoke("pergunta qualquer")
    assert "Pesquisa de satisfação" not in agent.invoke("/encerrar")


def test_survey_without_known_client(workdir, no_openai_key):
    agent = agent_for()
    agent.invoke("erro na impressora")
    agent.invoke("/encerrar")
    assert agent._last_closed[1] == ""
    assert "Nota 3 de 5 registrada." in agent.invoke("/satisfacao 3")


def test_satisfaction_usage(workdir, no_openai_key):
    assert "Uso: `/satisfacao 5" in agent_for().invoke("/satisfacao ótimo")
    assert "Nenhuma nota" in agent_for().invoke("/satisfacao")


def test_command_is_documented():
    from pathlib import Path

    from core import help as command_help

    assert any(cmd.startswith("/satisfacao") for _, _, commands in command_help.TOPICS for cmd, _ in commands)
    assert "/satisfacao" in Path("README.md").read_text(encoding="utf-8")
    assert "/satisfacao" in Path("docs/manual/index.html").read_text(encoding="utf-8")


# ------------------------------------ /relatorio ------------------------------------ #
def _conv(folder, stem):
    folder.mkdir(parents=True, exist_ok=True)
    start = datetime.strptime(stem, "%Y-%m-%d_%H%M%S")
    (folder / f"{stem}.md").write_text(
        f"### Usuário — {start:%d/%m/%Y %H:%M:%S}\n\npergunta\n\n"
        f"### SupAux — {start + timedelta(minutes=5):%d/%m/%Y %H:%M:%S}\n\nresposta\n\n", encoding="utf-8")


def test_monthly_report_shows_the_average(tmp_path):
    folder = tmp_path / "conversas"
    _conv(folder, "2026-12-10_140000")
    entries = [{"quando": "2026-12-10T15:00:00", "nota": n} for n in (2, 3, 3)]
    entries.append({"quando": "2026-11-10T15:00:00", "nota": 5})  # outro mês: fora
    text = report.monthly_report("2026-12", folder, tmp_path / "f.jsonl", tmp_path / "u.json",
                                 satisfaction_entries=entries)
    assert "| Satisfação do cliente | 2,7 de 5 (3 respostas) |" in text
    assert "😟 A nota média dos clientes ficou em 2,7 de 5" in text
    plain = report.monthly_report("2026-12", folder, tmp_path / "f.jsonl", tmp_path / "u.json")
    assert "Satisfação do cliente" not in plain


def test_weekly_report_filters_the_days(tmp_path):
    folder = tmp_path / "conversas"
    _conv(folder, "2026-12-10_140000")
    days = report.week_days(datetime(2026, 12, 12))
    entries = [{"quando": "2026-12-10T15:00:00", "nota": 4}, {"quando": "2026-11-01T15:00:00", "nota": 1}]
    text = report.weekly_report(days, folder, tmp_path / "f.jsonl", satisfaction_entries=entries)
    assert "| Satisfação do cliente | 4,0 de 5 (1 resposta) |" in text


# ----------------------------- configurações e storage ----------------------------- #
def test_settings_and_storage_lists():
    s = AppSettings()
    assert s.satisfaction_survey is True and s.satisfaction_link == ""
    assert "satisfacao.jsonl" in storage.PENDING_FILES
    assert "notas de satisfação" in storage.IMPORTERS
    assert any(table == "satisfacao" for _, table, *_ in storage._MINE)
    assert appdb.MIGRATIONS[-1][:2] == (7, "satisfacao")


def test_settings_dialog_has_the_fields(app):
    from gui.settings_dialog import SettingsDialog

    dlg = SettingsDialog(AppSettings(satisfaction_link="https://f.exemplo.com"))
    assert dlg.satisfaction_survey.isChecked() and dlg.satisfaction_link.text() == "https://f.exemplo.com"
    dlg.satisfaction_survey.setChecked(False)
    dlg.satisfaction_link.setText("  https://outro.exemplo.com  ")
    new = dlg._form_settings()
    assert new.satisfaction_survey is False and new.satisfaction_link == "https://outro.exemplo.com"


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


# --------------------------------- banco do SupAux --------------------------------- #
@needs_pg
def test_database_storage_and_team_panel_only_numbers(app_db, app_settings, tmp_path):
    assert satisfaction.record(5, "comentário privado", "c1", "Sol", db=app_db, now=NOW)
    assert satisfaction.record(3, "", "c2", "", db=app_db, now=NOW)
    joao, problem = appdb.open_from_settings(app_settings, analyst="joao", machine="PC-02")
    assert joao is not None, problem
    try:
        satisfaction.record(1, "outro privado", db=joao, now=NOW)
        assert [e["nota"] for e in satisfaction.load(db=app_db)] == [5, 3]  # só as próprias
        averages = satisfaction.team_averages(app_db, NOW - timedelta(days=1))
        assert averages["maria"] == (4.0, 2) and averages["joao"] == (1.0, 1)
        qlog = query_log.QueryLog(tmp_path / "q.jsonl", db=app_db)
        text, table = team_panel.build(qlog, None, 7, "semana", now=NOW + timedelta(hours=1))
        assert "| Satisfação |" in text and "4,0 (2)" in text and "1,0 (1)" in text
        assert "privado" not in text  # LGPD: nenhum comentário no painel
        assert "satisfacao_media" in table.columns
    finally:
        joao.close()


@needs_pg
def test_import_and_export(app_db, tmp_path):
    from core import db_export

    data = tmp_path / "data"
    data.mkdir()
    (data / "satisfacao.jsonl").write_text(
        json.dumps({"quando": "2026-12-01T10:00:00", "nota": 4, "comentario": "bom"}) + "\n", encoding="utf-8")
    assert storage.IMPORTERS["notas de satisfação"](app_db, data) == 1
    done = db_export.export_analyst(app_db, tmp_path / "out")
    assert done["notas de satisfação"] == 1
    assert '"nota": 4' in (tmp_path / "out" / "satisfacao.jsonl").read_text(encoding="utf-8")
