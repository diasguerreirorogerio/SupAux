"""v0.89.0: /sefaz (NF-e pelo Portal Nacional, NFC-e pelo servidor da SEFAZ) e o vigia que avisa."""
import socket
import ssl
import urllib.error
from datetime import datetime, timedelta

import pytest

import core.agent as agent_mod
from core import sefaz
from core.config import PERSONAL_FIELDS, AppSettings

HEADER = ("<tr><th>Autorizador</th><th>Autorização4</th><th>Retorno Autorização4</th>"
          "<th>Inutilização4</th><th>Consulta Protocolo4</th><th>Status Serviço4</th>"
          "<th>Tempo Médio</th><th>Consulta Cadastro4</th><th>Recepção Evento4</th></tr>")


def _row(uf, colors, tempo="1"):
    cells = [f'<td><img src="imagens/bola_{c}_P.png" /></td>' for c in colors]
    cells.insert(5, f"<td>{tempo}</td>")
    return f"<tr><td>{uf}</td>{''.join(cells)}</tr>"


def _page(go_colors, others=("verde",) * 7):
    return ("<html><table id='ctl00_ContentPlaceHolder1_gdvDisponibilidade2'>" + HEADER
            + _row("AM", others) + _row("GO", go_colors) + _row("SP", others) + "</table></html>")


GREEN = ("verde",) * 7


class Net:
    """GET falso: portal e servidor da NFC-e respondem o que o teste mandar."""

    def __init__(self, portal=None, nfce=None):
        self.portal, self.nfce, self.calls = portal, nfce, []

    def __call__(self, url, timeout, verify):
        self.calls.append((url, verify))
        answer = self.portal if url == sefaz.PORTAL_URL else self.nfce
        if callable(answer):
            answer = answer(verify)
        if isinstance(answer, BaseException):
            raise answer
        return answer


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


def _settings(**kw):
    return AppSettings(**kw)


# --------------------------------- portal ----------------------------------- #
def test_all_green_is_ok():
    part = sefaz.parse_portal(_page(GREEN), "GO")
    assert part.state == sefaz.OK and "7 serviços" in part.detail


def test_red_authorization_is_down_and_names_the_service():
    part = sefaz.parse_portal(_page(("vermelho",) + ("verde",) * 6), "go")
    assert part.state == sefaz.DOWN and "Autorização" in part.detail


def test_red_status_service_is_down():
    colors = ("verde", "verde", "verde", "verde", "vermelho", "verde", "verde")
    assert sefaz.parse_portal(_page(colors), "GO").state == sefaz.DOWN


def test_yellow_or_red_on_other_service_is_unstable():
    colors = ("verde", "verde", "verde", "verde", "verde", "amarela", "vermelha")
    part = sefaz.parse_portal(_page(colors), "GO")
    assert part.state == sefaz.UNSTABLE
    assert "Consulta Cadastro" in part.detail and "Recepção Evento" in part.detail


def test_other_ufs_do_not_count():
    part = sefaz.parse_portal(_page(GREEN, others=("vermelho",) * 7), "GO")
    assert part.state == sefaz.OK


def test_missing_uf_or_layout_change_is_unknown():
    assert sefaz.parse_portal(_page(GREEN), "MT").state == sefaz.UNKNOWN
    assert sefaz.parse_portal("<html>manutenção</html>", "GO").state == sefaz.UNKNOWN
    no_images = "<table>" + HEADER + "<tr><td>GO</td><td>ok</td></tr></table>"
    assert sefaz.parse_portal(no_images, "GO").state == sefaz.UNKNOWN


def test_portal_certificate_problem_retries_without_verification():
    def portal(verify):
        if verify:
            return urllib.error.URLError(ssl.SSLCertVerificationError("cadeia desconhecida"))
        return 200, _page(GREEN).encode()

    net = Net(portal=portal)
    part, answered = sefaz.check_portal("GO", net)
    assert part.state == sefaz.OK and answered
    assert net.calls == [(sefaz.PORTAL_URL, True), (sefaz.PORTAL_URL, False)]


def test_portal_down_or_error_page_is_unknown():
    part, answered = sefaz.check_portal("GO", Net(portal=urllib.error.URLError(socket.timeout("timed out"))))
    assert part.state == sefaz.UNKNOWN and "não respondeu a tempo" in part.detail and not answered
    part, answered = sefaz.check_portal("GO", Net(portal=(500, b"")))
    assert part.state == sefaz.UNKNOWN and "500" in part.detail and answered


# -------------------------------- servidor ---------------------------------- #
def test_probe_certificate_request_means_the_server_is_up():
    url = sefaz.NFCE_STATUS_URLS["GO"]
    assert sefaz.probe(url, Net(nfce=ssl.SSLError("handshake failure"))).state == sefaz.OK
    wrapped = urllib.error.URLError(ssl.SSLError("sslv3 alert handshake failure"))
    part = sefaz.probe(url, Net(nfce=wrapped))
    assert part.state == sefaz.OK and "certificado" in part.detail


def test_probe_timeout_refused_and_503_are_down():
    url = sefaz.NFCE_STATUS_URLS["GO"]
    part = sefaz.probe(url, Net(nfce=urllib.error.URLError(socket.timeout("timed out"))))
    assert part.state == sefaz.DOWN and "15 s" in part.detail
    part = sefaz.probe(url, Net(nfce=urllib.error.URLError(ConnectionRefusedError("recusada"))))
    assert part.state == sefaz.DOWN
    assert sefaz.probe(url, Net(nfce=(503, b""))).state == sefaz.DOWN


def test_probe_any_other_answer_is_up_but_slow_is_unstable():
    url = sefaz.NFCE_STATUS_URLS["GO"]
    ticks = iter([0.0, 0.2])
    part = sefaz.probe(url, Net(nfce=(500, b"soap fault")), clock=lambda: next(ticks))
    assert part.state == sefaz.OK and "200 ms" in part.detail
    ticks = iter([0.0, 12.0])
    part = sefaz.probe(url, Net(nfce=(200, b"")), clock=lambda: next(ticks))
    assert part.state == sefaz.UNSTABLE and "12 s" in part.detail


# -------------------------------- situação ---------------------------------- #
def test_check_and_report():
    net = Net(portal=(200, _page(GREEN).encode()), nfce=ssl.SSLError("cert"))
    status = sefaz.check(_settings(), net, now=datetime(2026, 12, 18, 9, 30))
    assert status.uf == "GO" and status.nfe.state == sefaz.OK and status.nfce.state == sefaz.OK
    text = sefaz.report(status)
    assert "SEFAZ GO" in text and "09:30" in text and "🟢 **NF-e:** no ar" in text
    assert "`/sefaz vigiar`" in text
    assert "a cada 15 min" in sefaz.report(status, 15)


def test_nothing_answers_means_our_internet_not_sefaz():
    offline = urllib.error.URLError(OSError("Name or service not known"))
    status = sefaz.check(_settings(), Net(portal=offline, nfce=offline))
    assert status.nfe.state == sefaz.UNKNOWN and status.nfce.state == sefaz.UNKNOWN
    assert "internet" in status.nfce.detail


def test_portal_ok_but_nfce_server_down_is_down():
    net = Net(portal=(200, _page(GREEN).encode()), nfce=urllib.error.URLError(socket.timeout("timed out")))
    assert sefaz.check(_settings(), net).nfce.state == sefaz.DOWN


def test_other_uf_without_known_address_and_custom_address():
    status = sefaz.check(_settings(sefaz_uf="mt"), Net(portal=(200, _page(GREEN).encode())))
    assert status.uf == "MT" and status.nfce.state == sefaz.UNKNOWN and "Configurações" in status.nfce.detail
    net = Net(portal=(200, b""), nfce=(200, b""))
    sefaz.check(_settings(sefaz_uf="MT", sefaz_nfce_url="https://nfce.sefaz.mt.gov.br/status"), net)
    assert ("https://nfce.sefaz.mt.gov.br/status", False) in net.calls


# ---------------------------------- vigia ----------------------------------- #
def _status(nfe, nfce, minute=0):
    return sefaz.Status("GO", sefaz.Part(nfe, "detalhe"), sefaz.Part(nfce, "detalhe"),
                        datetime(2026, 12, 18, 10, minute))


def test_watch_alerts_only_on_change():
    watch = sefaz.Watch()
    assert watch.alerts(_status(sefaz.OK, sefaz.OK)) == []  # começou no ar: nada a dizer
    assert watch.alerts(_status(sefaz.OK, sefaz.OK)) == []
    down = watch.alerts(_status(sefaz.DOWN, sefaz.OK, 10))
    assert len(down) == 1 and down[0].startswith("🔴 **SEFAZ GO: NF-e fora do ar** às 10:10")
    assert watch.alerts(_status(sefaz.DOWN, sefaz.OK)) == []  # continua fora: não repete
    assert watch.alerts(_status(sefaz.UNKNOWN, sefaz.UNKNOWN)) == []  # sem informação: ignora
    back = watch.alerts(_status(sefaz.OK, sefaz.UNSTABLE, 40))
    assert back[0].startswith("✅ **SEFAZ GO: NF-e voltou ao normal** às 10:40")
    assert back[1].startswith("🟡 **SEFAZ GO: NFC-e instável**")


def test_first_check_already_down_alerts():
    assert len(sefaz.Watch().alerts(_status(sefaz.OK, sefaz.DOWN))) == 1


def test_run_due_respects_interval_and_switch():
    net = Net(portal=(200, _page(("vermelho",) * 7).encode()), nfce=ssl.SSLError("cert"))
    watch, now = sefaz.Watch(), datetime(2026, 12, 18, 8, 0)
    assert sefaz.run_due(watch, _settings(sefaz_watch_minutes=0), net, now) == [] and net.calls == []
    settings = _settings(sefaz_watch_minutes=10)
    first = sefaz.run_due(watch, settings, net, now)
    assert len(first) == 1 and "NF-e fora do ar" in first[0]
    calls = len(net.calls)
    assert sefaz.run_due(watch, settings, net, now + timedelta(minutes=5)) == [] and len(net.calls) == calls
    assert sefaz.run_due(watch, settings, net, now + timedelta(minutes=10)) == []  # mesma situação
    assert len(net.calls) > calls


def test_run_due_never_raises():
    def broken(*a):
        raise RuntimeError("bug")

    assert sefaz.run_due(sefaz.Watch(), _settings(sefaz_watch_minutes=5), broken) == []


def test_command_turns_the_watch_on_and_off():
    settings, watch = _settings(), sefaz.Watch()
    watch.last_run = datetime.now()
    assert "a cada 10 min" in sefaz.command("vigiar", settings, watch)
    assert settings.sefaz_watch_minutes == 10 and watch.last_run is None
    sefaz.command("vigiar 1", settings, watch)
    assert settings.sefaz_watch_minutes == sefaz.MIN_WATCH_MIN
    sefaz.command("vigiar 999", settings, watch)
    assert settings.sefaz_watch_minutes == sefaz.MAX_WATCH_MIN
    assert "Uso" in sefaz.command("vigiar já", settings, watch)
    assert "desligado" in sefaz.command("parar", settings, watch) and settings.sefaz_watch_minutes == 0
    assert "Uso" in sefaz.command("qualquer", settings, watch)


def test_manual_check_updates_what_the_watch_knows():
    watch = sefaz.Watch()
    net = Net(portal=(200, _page(("vermelho",) * 7).encode()), nfce=ssl.SSLError("cert"))
    text = sefaz.command("", _settings(), watch, net)
    assert "🔴 **NF-e:** fora do ar" in text
    assert watch.known == {"NF-e": sefaz.DOWN, "NFC-e": sefaz.OK}


def test_watch_interval_is_personal():
    assert "sefaz_watch_minutes" in PERSONAL_FIELDS
    assert "sefaz_uf" not in PERSONAL_FIELDS  # a UF vale para a equipe toda


# --------------------------------- no app ----------------------------------- #
def test_command_registered_and_runs_with_the_monitors(workdir, no_openai_key, monkeypatch):
    net = Net(portal=(200, _page(("vermelho",) * 7).encode()), nfce=ssl.SSLError("cert"))
    monkeypatch.setattr(sefaz, "http_get", net)
    agent = agent_mod.build_agent(AppSettings(save_history=False, sefaz_watch_minutes=10))
    assert "/sefaz" in agent.command_names()
    assert "NF-e:** fora do ar" in agent.invoke("/sefaz")
    agent.sefaz_watch = sefaz.Watch()  # esquece o que a consulta manual viu
    alerts = agent.run_due_monitors()
    assert any("SEFAZ GO: NF-e fora do ar" in a for a in alerts)
    assert agent.run_due_monitors() == []  # dentro do intervalo, não confere de novo


def test_tray_sends_the_sefaz_alert_to_the_phone(app, monkeypatch):
    from core import phone_alerts
    from gui import tray_app

    monkeypatch.setenv(phone_alerts.TELEGRAM_TOKEN_ENV, "123:abc")
    sent = []
    stub = type("Stub", (), {})()
    stub.settings = AppSettings(phone_telegram_chat="123")
    stub.tray = type("T", (), {"isVisible": lambda self: True, "showMessage": lambda self, *a: None})()
    stub._dnd_until, stub._dnd_missed, stub._phone_held = None, 0, 0
    stub.do_not_disturb = lambda: False
    stub._send_to_phone = sent.append
    stub.to_phone = lambda event, text: tray_app.TrayApp.to_phone(stub, event, text)
    tray_app.TrayApp._on_monitor_alert(stub, "🔴 **SEFAZ GO: NF-e fora do ar** às 10:10 (vermelho). "
                                             "Veja com `/sefaz`.")
    assert sent == ["🔴 SEFAZ GO: NF-e fora do ar às 10:10 (vermelho). Veja com /sefaz."]


def test_settings_dialog_has_fiscal_tab(app):
    from gui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(AppSettings(sefaz_uf="GO", sefaz_watch_minutes=15))
    try:
        result = dialog.result_settings()
        assert result.sefaz_uf == "GO" and result.sefaz_watch_minutes == 15
        dialog.sefaz_uf.setText("mt")
        dialog.sefaz_watch.setValue(2)
        result = dialog.result_settings()
        assert result.sefaz_uf == "MT" and result.sefaz_watch_minutes == sefaz.MIN_WATCH_MIN
        dialog.sefaz_watch.setValue(0)
        assert dialog.result_settings().sefaz_watch_minutes == 0
    finally:
        dialog.deleteLater()
