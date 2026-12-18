"""v0.90.0: vencimento do certificado digital por cliente (/certificados) e avisos 30 e 7 dias antes."""
from datetime import date, datetime

import pytest

import core.agent as agent_mod
from core import certificates
from core.config import AppSettings
from core.notes import NoteBook

TODAY = date(2026, 12, 18)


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


# --------------------------------- notas ------------------------------------ #
@pytest.mark.parametrize("text, expected", [
    ("certificado: vence 15/03/2027", date(2027, 3, 15)),
    ("certificado: 15/03/2027", date(2027, 3, 15)),
    ("Certificado A1 vence em 5/3/27", date(2027, 3, 5)),
    ("validade do certificado digital: 01/02/2027", date(2027, 2, 1)),
    ("cert e-CNPJ: 10/10/2027", date(2027, 10, 10)),
    ("certificado digital válido até 30/06/2027", date(2027, 6, 30)),
    ("certificado expira 01/01/2028", date(2028, 1, 1)),
    ("trocou o certificado digital em 01/10", None),  # sem ano e sem "vence": não é validade
    ("trocou o certificado digital em 01/10/2026", None),  # data da troca, não da validade
    ("certificado: vence 31/02/2027", None),  # data impossível
    ("ligou às 10h", None),
])
def test_parse_note(text, expected):
    assert certificates.parse_note(text) == expected


def test_newest_note_wins_and_clients_sorted_by_date(tmp_path):
    book = _book(tmp_path, [
        ("Padaria Silva", "certificado: vence 10/01/2027"),
        ("Mercado Sol", "certificado: vence 20/12/2026"),
        ("Padaria Silva", "renovou. certificado: vence 10/01/2028"),
        ("Padaria Silva", "ligou reclamando da impressora"),
        ("Loja Sem Cert", "trocou o certificado em 01/10"),
    ])
    certs = certificates.from_notes(book)
    assert [(c.client, c.expires) for c in certs] == [
        ("Mercado Sol", date(2026, 12, 20)), ("Padaria Silva", date(2028, 1, 10))]


def test_thresholds():
    assert certificates.thresholds("30,7") == [30, 7]
    assert certificates.thresholds("7; 30 , 15 dias") == [30, 15, 7]
    assert certificates.thresholds("") == [] and certificates.thresholds("0,999") == []


# -------------------------------- relatório --------------------------------- #
def test_report_lists_and_filters(tmp_path):
    book = _book(tmp_path, [
        ("Mercado Sol", "certificado: vence 20/12/2026"),
        ("Padaria Silva", "certificado: vence 10/01/2027"),
        ("Posto Rio", "certificado: vence 10/06/2027"),
        ("Bar Velho", "certificado: vence 01/12/2026"),
    ])
    certs = certificates.from_notes(book)
    text = certificates.report(certs, today=TODAY)
    assert text.startswith("📜 **Certificados digitais** (4): 1 vencido(s), 2 vencendo em até 30 dias")
    assert "| Bar Velho | 01/12/2026 | 🔴 venceu há 17 dia(s) |" in text
    assert "| Mercado Sol | 20/12/2026 | 🔴 vence em 2 dias |" in text
    assert "| Padaria Silva | 10/01/2027 | 🟡 vence em 23 dias |" in text
    assert "🟢 vence em 174 dias" in text
    short = certificates.report(certs, "30", today=TODAY)
    assert "Posto Rio" not in short and "Bar Velho" in short
    assert "Nenhum certificado vence" in certificates.report(certs[3:], "30", today=TODAY)
    assert "Uso" in certificates.report(certs, "logo", today=TODAY)
    assert "/nota Padaria Silva | certificado" in certificates.report([], today=TODAY)


def test_client_line(tmp_path):
    book = _book(tmp_path, [("Padaria Silva", "certificado: vence 25/12/2026")])
    assert certificates.client_line(book, "Padaria Silva", TODAY) == \
        "🔴 **Certificado digital:** vence em 7 dias (25/12/2026)."
    assert certificates.client_line(book, "Outro", TODAY) == ""


# ---------------------------------- avisos ---------------------------------- #
def _cert(client, expires):
    return certificates.Certificate(client, expires, "01/01/2026 08:00")


def test_alert_at_30_then_7_then_on_the_day_once_each():
    sent = set()
    cert = [_cert("Padaria Silva", date(2027, 1, 31))]
    day = lambda d: certificates.due_alerts(cert, sent, d, "30,7")  # noqa: E731
    assert day(date(2026, 12, 31)) == []  # faltam 31
    first = day(date(2027, 1, 1))
    assert first == ["🟡 **Certificado digital de Padaria Silva vence em 30 dias** (31/01/2027). "
                     "Combine a renovação com o cliente; veja todos com `/certificados`."]
    assert day(date(2027, 1, 2)) == []  # já avisou o de 30
    assert day(date(2027, 1, 24))[0].startswith("🔴 **Certificado digital de Padaria Silva vence em 7 dias**")
    assert day(date(2027, 1, 25)) == []
    assert "vence hoje" in day(date(2027, 1, 31))[0]
    assert day(date(2027, 2, 2)) == []


def test_late_start_gives_only_the_nearest_alert():
    sent = set()
    alerts = certificates.due_alerts([_cert("Mercado Sol", date(2026, 12, 23))], sent, TODAY, "30,7")
    assert len(alerts) == 1 and "vence em 5 dias" in alerts[0]
    assert certificates.due_alerts([_cert("Mercado Sol", date(2026, 12, 23))], sent, TODAY, "30,7") == []


def test_expired_long_ago_is_quiet_and_renewal_alerts_again():
    sent = set()
    assert certificates.due_alerts([_cert("Bar", date(2026, 10, 1))], sent, TODAY, "30,7") == []
    assert len(certificates.due_alerts([_cert("Bar", date(2026, 12, 10))], sent, TODAY, "30,7")) == 1
    # renovou: data nova, ciclo de avisos novo
    assert certificates.due_alerts([_cert("Bar", date(2027, 12, 10))], sent, TODAY, "30,7") == []
    assert len(certificates.due_alerts([_cert("Bar", date(2027, 12, 10))], sent, date(2027, 11, 12), "30,7")) == 1


def test_no_thresholds_means_only_on_the_day():
    sent = set()
    assert certificates.due_alerts([_cert("Bar", date(2026, 12, 25))], sent, TODAY, "") == []
    assert len(certificates.due_alerts([_cert("Bar", date(2026, 12, 18))], sent, TODAY, "")) == 1


def test_watch_checks_once_a_day_and_remembers_across_restarts(tmp_path):
    book = _book(tmp_path, [("Padaria Silva", "certificado: vence 25/12/2026")])
    settings = AppSettings(cert_alert_days="30,7")
    path = tmp_path / "avisados.json"
    watch = certificates.Watch(path)
    assert len(watch.run_due(book, settings, datetime(2026, 12, 18, 9))) == 1
    assert watch.run_due(book, settings, datetime(2026, 12, 18, 15)) == []
    restarted = certificates.Watch(path)  # app reaberto no mesmo dia
    assert restarted.run_due(book, settings, datetime(2026, 12, 18, 16)) == []
    assert path.exists()


def test_watch_survives_a_broken_file(tmp_path):
    book = _book(tmp_path, [("Padaria Silva", "certificado: vence 25/12/2026")])
    path = tmp_path / "avisados.json"
    path.write_text("{quebrado", encoding="utf-8")
    alerts = certificates.Watch(path).run_due(book, AppSettings(), datetime(2026, 12, 18, 9))
    assert len(alerts) == 1


# --------------------------------- no app ----------------------------------- #
def test_command_client_report_and_monitor_cycle(workdir, no_openai_key, monkeypatch):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "/certificados" in agent.command_names()
    agent.invoke("/nota Padaria Silva | certificado: vence 01/01/2020")
    agent.invoke(f"/nota Mercado Sol | certificado: vence {date.today():%d/%m/%Y}")
    text = agent.invoke("/certificados")
    assert "Mercado Sol" in text and "vence hoje" in text and "Padaria Silva" in text
    assert "vence hoje" in agent.invoke("/cliente Mercado Sol")
    alerts = agent.run_due_monitors()
    assert any("Certificado digital de Mercado Sol vence hoje" in a for a in alerts)
    assert not any("Padaria Silva" in a for a in alerts)  # vencido há anos: quieto
    assert (workdir / "data" / "certificados_avisados.json").exists()
    assert agent.run_due_monitors() == []


def test_settings_dialog_cert_days(app):
    from gui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(AppSettings(cert_alert_days="30,7"))
    try:
        assert dialog.result_settings().cert_alert_days == "30,7"
        dialog.cert_alert_days.setText("7, 15 e 45")
        assert dialog.result_settings().cert_alert_days == "45,15,7"
        dialog.cert_alert_days.setText("")
        assert dialog.result_settings().cert_alert_days == ""
    finally:
        dialog.deleteLater()
