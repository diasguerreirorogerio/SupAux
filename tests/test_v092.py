"""v0.92.0: relatório mensal automático (sai sozinho no dia 1, por e-mail e/ou celular)."""
import json
from datetime import datetime
from pathlib import Path

import pytest

import core.agent as agent_mod
from core import auto_report, report
from core.config import PERSONAL_FIELDS, AppSettings

REPORT = """## Relatório de novembro de 2026

| Indicador | Valor |
|---|---|
| Atendimentos (conversas) | 12 em 8 dia(s) |
| Perguntas à IA/base | 30 |
| Tempo de atendimento | 3h no total |
| Comandos usados | 40 |
| Avaliações | 👍 5 · 👎 1 (83% positivas) |
| Uso da IA | 10 mil tokens |

**Destaques**
"""


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


class Fake:
    def __init__(self, email="✅ E-mail enviado para gestor@empresa.com.", phone="", text=REPORT):
        self.email_result, self.phone_result, self.text = email, phone, text
        self.emails, self.phones, self.built = [], [], []

    def build(self, key):
        self.built.append(key)
        return self.text, Path("planilha.xlsx")

    def email(self, text, path, to):
        self.emails.append((text, path, to))
        return self.email_result

    def phone(self, text):
        self.phones.append(text)
        return self.phone_result

    def run(self, state, settings, now):
        return auto_report.run_due(state, settings, self.build, self.email, self.phone, report.month_label, now)


def _settings(**kw):
    base = dict(auto_report_channel="email", auto_report_to="gestor@empresa.com")
    base.update(kw)
    return AppSettings(**base)


def _state(tmp_path, last="2026-10"):
    path = tmp_path / "estado.json"
    if last is not None:
        path.write_text(json.dumps({"ultimo": last}), encoding="utf-8")
    return auto_report.State(path)


# --------------------------------- básico ----------------------------------- #
def test_previous_month_and_channel():
    assert auto_report.previous_month(datetime(2026, 1, 1)) == "2025-12"
    assert auto_report.previous_month(datetime(2026, 12, 18)) == "2026-11"
    assert auto_report.channel(AppSettings(auto_report_channel="Ambos")) == "ambos"
    assert auto_report.channel(AppSettings(auto_report_channel="fax")) == ""


def test_recipient_falls_back_to_default():
    assert auto_report.recipients(AppSettings(email_default_to="a@b.com")) == "a@b.com"
    assert auto_report.recipients(AppSettings(email_default_to="a@b.com", auto_report_to="c@d.com")) == "c@d.com"


def test_phone_summary_is_short_and_keeps_the_key_numbers():
    text = auto_report.phone_summary(REPORT)
    assert text.startswith("📊 Relatório de novembro de 2026")
    assert "Atendimentos (conversas): 12 em 8 dia(s)" in text and "Avaliações" in text
    assert "Comandos usados" not in text and "Uso da IA" not in text and "|" not in text
    assert len(text) < 1000


def test_personal_fields():
    assert {"auto_report_channel", "auto_report_to"} <= PERSONAL_FIELDS


# ------------------------------- agendamento -------------------------------- #
def test_sends_once_on_day_one(tmp_path):
    fake, state = Fake(), _state(tmp_path)
    alerts = fake.run(state, _settings(), datetime(2026, 12, 1, 8))
    assert alerts == ["📊 **Relatório de novembro de 2026 enviado** para gestor@empresa.com."]
    assert fake.built == ["2026-11"] and fake.emails[0][2] == "gestor@empresa.com"
    assert json.loads((tmp_path / "estado.json").read_text(encoding="utf-8"))["ultimo"] == "2026-11"
    assert fake.run(state, _settings(), datetime(2026, 12, 1, 9)) == []
    assert fake.run(auto_report.State(tmp_path / "estado.json"), _settings(), datetime(2026, 12, 2, 9)) == []
    assert len(fake.emails) == 1


def test_waits_for_the_morning_and_catches_up_later(tmp_path):
    fake, state = Fake(), _state(tmp_path)
    assert fake.run(state, _settings(), datetime(2026, 12, 1, 3)) == []
    assert fake.built == []
    assert fake.run(state, _settings(), datetime(2026, 12, 4, 10))  # computador desligado no dia 1
    assert fake.built == ["2026-11"]


def test_first_enable_waits_for_next_day_one(tmp_path):
    fake, state = Fake(), _state(tmp_path, last=None)
    assert fake.run(state, _settings(), datetime(2026, 12, 18, 10)) == []
    assert fake.built == [] and state.last == "2026-11"
    assert fake.run(state, _settings(), datetime(2027, 1, 1, 8))
    assert fake.built == ["2026-12"]


def test_first_enable_on_day_one_sends(tmp_path):
    fake = Fake()
    assert fake.run(_state(tmp_path, last=None), _settings(), datetime(2026, 12, 1, 9))
    assert fake.built == ["2026-11"]


def test_off_does_nothing(tmp_path):
    fake = Fake()
    assert fake.run(_state(tmp_path), _settings(auto_report_channel=""), datetime(2026, 12, 1, 9)) == []
    assert fake.built == []


def test_failure_alerts_once_and_retries_hourly(tmp_path):
    fake, state = Fake(email="⚠ Falha ao enviar o e-mail: timeout"), _state(tmp_path)
    alerts = fake.run(state, _settings(), datetime(2026, 12, 1, 8))
    assert len(alerts) == 1 and "não saiu" in alerts[0] and "timeout" in alerts[0]
    assert fake.run(state, _settings(), datetime(2026, 12, 1, 8, 30)) == []  # ainda não fez 1 hora
    assert len(fake.emails) == 1
    assert fake.run(state, _settings(), datetime(2026, 12, 1, 9, 5)) == []  # tentou de novo, sem repetir aviso
    assert len(fake.emails) == 2
    fake.email_result = "✅ E-mail enviado para gestor@empresa.com."
    assert "enviado" in fake.run(state, _settings(), datetime(2026, 12, 1, 10, 10))[0]
    assert state.last == "2026-11"


def test_both_channels_and_partial_failure(tmp_path):
    fake = Fake(phone="o Telegram respondeu 401 (token do bot inválido)")
    alerts = fake.run(_state(tmp_path), _settings(auto_report_channel="ambos"), datetime(2026, 12, 1, 8))
    assert "enviado** para gestor@empresa.com" in alerts[0] and "celular: o Telegram respondeu 401" in alerts[0]
    assert fake.phones and fake.phones[0].startswith("📊 Relatório de novembro")


def test_phone_only(tmp_path):
    fake = Fake()
    alerts = fake.run(_state(tmp_path), _settings(auto_report_channel="celular"), datetime(2026, 12, 1, 8))
    assert "enviado** para celular" in alerts[0] and fake.emails == []


def test_email_without_recipient(tmp_path):
    fake = Fake()
    alerts = fake.run(_state(tmp_path), _settings(auto_report_to=""), datetime(2026, 12, 1, 8))
    assert "sem destinatário" in alerts[0] and fake.emails == []


def test_empty_month_is_marked_without_sending(tmp_path):
    fake, state = Fake(text="Nada registrado em **novembro de 2026**."), _state(tmp_path)
    assert fake.run(state, _settings(), datetime(2026, 12, 1, 8)) == []
    assert fake.emails == [] and state.last == "2026-11"


def test_broken_state_file_and_exception_in_build(tmp_path):
    path = tmp_path / "estado.json"
    path.write_text("{quebrado", encoding="utf-8")
    fake = Fake()
    fake.build = lambda key: 1 / 0
    alerts = fake.run(auto_report.State(path), _settings(), datetime(2026, 12, 1, 8))
    assert len(alerts) == 1 and "erro inesperado" in alerts[0]


def test_status_text(tmp_path):
    assert "desligado" in auto_report.status(_state(tmp_path), _settings(auto_report_channel=""), report.month_label)
    text = auto_report.status(_state(tmp_path), _settings(), report.month_label, datetime(2026, 12, 18))
    assert "ligado, por e-mail" in text and "gestor@empresa.com" in text
    assert "Pendente: novembro de 2026" in text and "01/01/2027" in text


# ---------------------------------- no app ---------------------------------- #
def test_agent_sends_by_email_without_dialog(workdir, no_openai_key, monkeypatch):
    sent = []
    monkeypatch.setattr(agent_mod.mail, "_deliver", lambda draft, cfg: sent.append(draft))
    settings = AppSettings(save_history=True, smtp_host="smtp.empresa.com", smtp_from="supaux@empresa.com",
                           auto_report_channel="email", auto_report_to="gestor@empresa.com")
    agent = agent_mod.build_agent(settings)
    asked = []
    agent.confirm_email = lambda draft: asked.append(draft) or False  # o automático não pergunta
    folder = report.conv_store.resolve(agent_mod.HISTORY_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "2026-11-05-090000.md").write_text(
        "### Usuário — 05/11/2026 09:00:00\n\nerro na impressora\n\n### SupAux — 05/11/2026 09:10:00\n\nok\n",
        encoding="utf-8")
    agent.auto_report.path = workdir / "data" / "relatorio_automatico.json"
    agent.auto_report.loaded, agent.auto_report.last = True, "2026-10"
    alerts = agent._auto_report_due(datetime(2026, 12, 1, 8))
    assert alerts and "enviado** para gestor@empresa.com" in alerts[0]
    assert asked == [] and len(sent) == 1
    assert sent[0].to == ["gestor@empresa.com"] and "novembro de 2026" in sent[0].subject
    assert sent[0].attachment_path and sent[0].attachment_path.endswith(".xlsx")
    # pelo comando, o e-mail pede confirmação como sempre
    assert "não saiu" in agent.invoke("/relatorio automatico agora")
    assert len(asked) == 1


def test_agent_command_status(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "desligado" in agent.invoke("/relatorio automatico")
    assert "desligado" in agent.invoke("/relatorio automático agora")


def test_settings_dialog_auto_report(app):
    from gui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(AppSettings(auto_report_channel="ambos", auto_report_to="x@y.com"))
    try:
        result = dialog.result_settings()
        assert (result.auto_report_channel, result.auto_report_to) == ("ambos", "x@y.com")
        dialog.auto_report_channel.setCurrentIndex(dialog.auto_report_channel.findData(""))
        assert dialog.result_settings().auto_report_channel == ""
    finally:
        dialog.deleteLater()
