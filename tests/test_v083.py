"""v0.83.0: avisos no celular pelo Telegram e/ou WhatsApp (CallMeBot ou Evolution API)."""
import io
import json
import urllib.error
import urllib.parse
from datetime import datetime, timedelta

import pytest

import core.agent as agent_mod
from core import phone_alerts
from core.config import PERSONAL_FIELDS, AppSettings, export_settings

TOKEN = "123456:ABC-segredo-do-bot"
KEY = "chave-whatsapp-secreta"
ENV = {phone_alerts.TELEGRAM_TOKEN_ENV: TOKEN, phone_alerts.WHATSAPP_KEY_ENV: KEY}


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Opener:
    """Registra as requisições e responde com o que o teste mandar."""

    def __init__(self, body=b'{"ok": true}', error=None):
        self.requests, self.body, self.error = [], body, error

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return FakeResponse(self.body)


def _settings(**kw):
    base = dict(phone_telegram_chat="", phone_whatsapp_provider="", phone_whatsapp_number="")
    base.update(kw)
    return AppSettings(**base)


# ------------------------------- configuração -------------------------------- #
def test_nothing_configured_is_off():
    cfg = phone_alerts.PhoneConfig.from_settings(AppSettings(), ENV)
    assert not cfg.enabled and cfg.problems() == []
    assert "desligados" in phone_alerts.status(AppSettings(), ENV)
    assert phone_alerts.diagnostic(AppSettings(), ENV) == (None, "não configurado (Configurações → Celular)")


def test_problems_explain_what_is_missing():
    cfg = phone_alerts.PhoneConfig.from_settings(_settings(phone_telegram_chat="123"), {})
    assert not cfg.enabled and "SUPAUX_TELEGRAM_TOKEN" in cfg.telegram_problem()
    cfg = phone_alerts.PhoneConfig.from_settings(_settings(phone_telegram_chat="meu id"), ENV)
    assert "número" in cfg.telegram_problem()
    cfg = phone_alerts.PhoneConfig.from_settings(
        _settings(phone_whatsapp_provider="callmebot", phone_whatsapp_number="6299"), ENV)
    assert "curto demais" in cfg.whatsapp_problem()
    cfg = phone_alerts.PhoneConfig.from_settings(
        _settings(phone_whatsapp_provider="evolution", phone_whatsapp_number="5562999998888"), ENV)
    assert "Evolution" in cfg.whatsapp_problem()
    cfg = phone_alerts.PhoneConfig.from_settings(
        _settings(phone_whatsapp_provider="zap", phone_whatsapp_number="5562999998888"), ENV)
    assert "não existe" in cfg.whatsapp_problem()
    ok, msg = phone_alerts.diagnostic(_settings(phone_telegram_chat="123"), {})
    assert ok is False and "SUPAUX_TELEGRAM_TOKEN" in msg


def test_number_is_cleaned_and_events_filtered():
    cfg = phone_alerts.PhoneConfig.from_settings(
        _settings(phone_whatsapp_provider="callmebot", phone_whatsapp_number="+55 (62) 99999-8888",
                  phone_alert_events="lembretes,xyz"), ENV)
    assert cfg.whatsapp_phone == "5562999998888" and cfg.whatsapp_on
    assert cfg.wants("lembretes") and not cfg.wants("monitores") and not cfg.wants("xyz")


def test_phone_fields_are_personal_and_not_exported(tmp_path):
    assert {"phone_telegram_chat", "phone_whatsapp_number", "phone_alert_events"} <= PERSONAL_FIELDS
    path = tmp_path / "cfg.json"
    export_settings(_settings(phone_telegram_chat="999", phone_whatsapp_number="5562999998888",
                              phone_whatsapp_url="https://evo.empresa"), path)
    data = json.loads(path.read_text(encoding="utf-8"))["configuracoes"]
    assert "phone_telegram_chat" not in data and "phone_whatsapp_number" not in data
    assert data["phone_whatsapp_url"] == "https://evo.empresa"  # servidor da equipe pode ir


# ---------------------------------- envio ----------------------------------- #
def test_telegram_request():
    opener = Opener()
    cfg = phone_alerts.PhoneConfig.from_settings(_settings(phone_telegram_chat="123"), ENV)
    results = phone_alerts.send("⏰ Lembrete: **ligar** para [Ana](http://x)", cfg, opener)
    assert results == [("Telegram", True, "enviado")]
    req = opener.requests[0]
    assert req.full_url == f"https://api.telegram.org/bot{TOKEN}/sendMessage" and req.get_method() == "POST"
    body = json.loads(req.data.decode("utf-8"))
    assert body["chat_id"] == "123" and body["text"] == "SupAux: ⏰ Lembrete: ligar para Ana"


def test_callmebot_request_and_bold():
    opener = Opener(body=b"<p>Message queued. You will receive it in a few seconds.</p>")
    cfg = phone_alerts.PhoneConfig.from_settings(
        _settings(phone_whatsapp_provider="callmebot", phone_whatsapp_number="5562999998888"), ENV)
    assert phone_alerts.send("**Monitor `x`:** 2 linha(s)", cfg, opener) == [("WhatsApp", True, "enviado")]
    url = urllib.parse.urlparse(opener.requests[0].full_url)
    query = urllib.parse.parse_qs(url.query)
    assert url.netloc == "api.callmebot.com" and query["phone"] == ["+5562999998888"]
    assert query["text"] == ["SupAux: *Monitor x:* 2 linha(s)"] and query["apikey"] == [KEY]


def test_callmebot_refusal_with_200_is_a_failure():
    opener = Opener(body=b"APIKey is invalid. Please check your apikey")
    cfg = phone_alerts.PhoneConfig.from_settings(
        _settings(phone_whatsapp_provider="callmebot", phone_whatsapp_number="5562999998888"), ENV)
    [(name, ok, detail)] = phone_alerts.send("oi", cfg, opener)
    assert name == "WhatsApp" and not ok and "CallMeBot recusou" in detail


def test_evolution_request():
    opener = Opener(body=b'{"key": {"id": "1"}}')
    cfg = phone_alerts.PhoneConfig.from_settings(
        _settings(phone_whatsapp_provider="evolution", phone_whatsapp_number="5562999998888",
                  phone_whatsapp_url="https://evo.empresa/", phone_whatsapp_instance="suporte 1"), ENV)
    assert phone_alerts.send("oi", cfg, opener)[0][1] is True
    req = opener.requests[0]
    assert req.full_url == "https://evo.empresa/message/sendText/suporte%201"
    assert req.get_header("Apikey") == KEY
    assert json.loads(req.data) == {"number": "5562999998888", "text": "SupAux: oi"}


def test_errors_never_show_the_secret():
    error = urllib.error.URLError(f"falhou em https://api.telegram.org/bot{TOKEN}/sendMessage")
    cfg = phone_alerts.PhoneConfig.from_settings(_settings(phone_telegram_chat="123"), ENV)
    [(_, ok, detail)] = phone_alerts.send("oi", cfg, Opener(error=error))
    assert not ok and TOKEN not in detail and "***" in detail
    http = urllib.error.HTTPError("u", 401, "Unauthorized", {}, None)
    [(_, ok, detail)] = phone_alerts.send("oi", cfg, Opener(error=http))
    assert not ok and "token do bot inválido" in detail


def test_personal_data_masked_when_setting_on():
    opener = Opener()
    settings = _settings(phone_telegram_chat="123")
    cfg = phone_alerts.PhoneConfig.from_settings(settings, ENV)
    phone_alerts.send("ligar para o CPF 529.982.247-25", cfg, opener)
    assert "529.982.247-25" not in json.loads(opener.requests[0].data)["text"]
    settings.mask_personal_data = False
    cfg = phone_alerts.PhoneConfig.from_settings(settings, ENV)
    phone_alerts.send("ligar para o CPF 529.982.247-25", cfg, opener)
    assert "529.982.247-25" in json.loads(opener.requests[1].data)["text"]


def test_both_channels_and_notify_respects_events():
    opener = Opener(body=b'{"ok": true}')
    settings = _settings(phone_telegram_chat="123", phone_whatsapp_provider="callmebot",
                         phone_whatsapp_number="5562999998888", phone_alert_events="lembretes")
    assert [r[0] for r in phone_alerts.notify("lembretes", "oi", settings, ENV, opener)] == ["Telegram", "WhatsApp"]
    assert phone_alerts.notify("monitores", "oi", settings, ENV, opener) == []
    assert len(opener.requests) == 2


def test_long_text_is_cut():
    assert len(phone_alerts.plain_text("x" * 5000)) == phone_alerts.MAX_CHARS


# --------------------------------- comando ---------------------------------- #
def test_command_status_and_test():
    settings = _settings(phone_telegram_chat="123")
    text = phone_alerts.command("", settings, ENV)
    assert "**Canais:** Telegram" in text and "lembretes, monitores, recados da equipe" in text
    assert "`/celular testar`" in text
    opener = Opener()
    assert phone_alerts.command("testar", settings, ENV, opener) == "✅ Teste enviado por Telegram."
    assert phone_alerts.TEST_MESSAGE in json.loads(opener.requests[0].data)["text"]
    failed = phone_alerts.command("testar", settings, ENV, Opener(error=urllib.error.URLError("sem rede")))
    assert failed.startswith("⚠ Telegram: não foi possível falar com o Telegram")


def test_command_registered_and_diagnostics(workdir, no_openai_key, monkeypatch):
    monkeypatch.delenv(phone_alerts.TELEGRAM_TOKEN_ENV, raising=False)
    agent = agent_mod.build_agent(AppSettings(save_history=False, phone_telegram_chat="123"))
    assert "/celular" in agent.command_names()
    assert "SUPAUX_TELEGRAM_TOKEN" in agent.invoke("/celular")
    assert "| ❌ | Avisos no celular |" in agent.invoke("/diagnostico")


# --------------------------------- bandeja ---------------------------------- #
def _tray_stub(settings):
    from gui import tray_app

    sent, shown = [], []
    stub = type("Stub", (), {})()
    stub.settings = settings
    stub.tray = type("T", (), {"isVisible": lambda self: True,
                               "showMessage": lambda self, title, text, *a: shown.append(text)})()
    stub._dnd_until, stub._dnd_missed, stub._phone_held = None, 0, 0
    stub.dnd_menu = type("M", (), {"setTitle": lambda self, t: None})()
    stub.dnd_off_action = type("A", (), {"setEnabled": lambda self, v: None})()
    stub._update_tooltip = lambda: None
    stub.set_do_not_disturb = lambda until: tray_app.TrayApp.set_do_not_disturb(stub, until)
    stub.do_not_disturb = lambda: tray_app.TrayApp.do_not_disturb(stub)
    stub._send_to_phone = sent.append
    stub.to_phone = lambda event, text: tray_app.TrayApp.to_phone(stub, event, text)
    return tray_app, stub, sent, shown


def test_tray_sends_only_wanted_events(app, monkeypatch):
    monkeypatch.setenv(phone_alerts.TELEGRAM_TOKEN_ENV, TOKEN)
    tray_app, stub, sent, _ = _tray_stub(_settings(phone_telegram_chat="123",
                                                   phone_alert_events="monitores"))
    tray_app.TrayApp._on_monitor_alert(stub, "🔔 **Monitor `x`:** 2 linha(s)\n\n| cpf | 529.982.247-25 |")
    stub.to_phone("lembretes", "não vai")
    assert sent == ["🔔 Monitor x: 2 linha(s)"]  # só a primeira linha, nunca as linhas do banco


def test_tray_holds_phone_during_do_not_disturb(app, monkeypatch):
    monkeypatch.setenv(phone_alerts.TELEGRAM_TOKEN_ENV, TOKEN)
    tray_app, stub, sent, _ = _tray_stub(_settings(phone_telegram_chat="123"))
    stub.set_do_not_disturb(datetime.now() + timedelta(hours=1))
    stub.to_phone("lembretes", "ligar")
    tray_app.TrayApp._on_monitor_alert(stub, "🔔 **Monitor `x`:** 1 linha(s)")
    assert sent == [] and stub._phone_held == 2
    stub.set_do_not_disturb(None)
    assert sent == ["Não perturbe terminou: 2 aviso(s) esperando no chat."] and stub._phone_held == 0


def test_tray_without_phone_config_does_nothing(app, monkeypatch):
    monkeypatch.delenv(phone_alerts.TELEGRAM_TOKEN_ENV, raising=False)
    tray_app, stub, sent, _ = _tray_stub(_settings())
    stub.to_phone("lembretes", "ligar")
    stub.set_do_not_disturb(datetime.now() + timedelta(hours=1))
    stub.to_phone("lembretes", "ligar")
    stub.set_do_not_disturb(None)
    assert sent == [] and stub._phone_held == 0


def test_tray_forwards_team_notices(app, workdir, monkeypatch):
    from core import handoff
    from core.reminders import ReminderStore

    monkeypatch.setenv("SUPAUX_USUARIO", "maria")
    monkeypatch.setenv(phone_alerts.TELEGRAM_TOKEN_ENV, TOKEN)
    folder = workdir / "equipe"
    handoff.send(folder, "ana", "maria", handoff.KIND_NOTICE, "📢 NF-e fora do ar (de ana)")
    handoff.send(folder, "joao", "maria", handoff.KIND_ATTENDANCE, "resumo do atendimento")
    tray_app, stub, sent, _ = _tray_stub(_settings(phone_telegram_chat="123", team_folder=str(folder)))
    stub.reminders = ReminderStore(workdir / "lembretes.json")
    stub.chat = type("C", (), {"add_message": lambda self, t, r: None})()
    stub.notify = lambda text: None
    stub._inbox_notified = set()
    tray_app.TrayApp.check_team_inbox(stub)
    assert len(sent) == 1
    assert "📢 NF-e fora do ar (de ana)" in sent[0] and "joao passou um atendimento" in sent[0]
    assert "resumo do atendimento" not in sent[0]  # o conteúdo do atendimento fica no SupAux


def test_settings_dialog_has_phone_tab(app):
    from gui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(_settings(phone_telegram_chat="42", phone_whatsapp_provider="evolution",
                                      phone_alert_events="equipe"))
    try:
        result = dialog.result_settings()
        assert result.phone_telegram_chat == "42" and result.phone_whatsapp_provider == "evolution"
        assert result.phone_alert_events == "equipe"
        dialog.phone_events["lembretes"].setChecked(True)
        dialog.phone_whatsapp_provider.setCurrentIndex(0)
        result = dialog.result_settings()
        assert result.phone_alert_events == "lembretes,equipe" and result.phone_whatsapp_provider == ""
    finally:
        dialog.deleteLater()
