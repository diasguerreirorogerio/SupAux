"""Rodada 72: /relatorio ... enviar <e-mail> (texto no corpo, planilha anexada)."""
from datetime import datetime
from pathlib import Path

import pytest

from tests.test_email import FakeSMTP
from tests.test_round65 import write
from tests.test_round68 import chat

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def smtp(monkeypatch):
    import smtplib

    FakeSMTP.sent = []
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)


@pytest.fixture
def agent(tmp_path, monkeypatch):
    from core import agent as agent_mod
    from core.config import AppSettings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    today = datetime.now()
    write(tmp_path / "data" / "conversas", f"{today:%Y-%m-%d}_090000.md",
          chat(today.strftime("%d/%m/%Y"), 15, "pergunta de hoje"))
    a = agent_mod.build_agent(AppSettings(save_history=False, smtp_host="smtp.empresa.com",
                                          smtp_from="bot@empresa.com"))
    a.seen = []
    a.confirm_email = lambda d: a.seen.append(d) or True
    return a


def test_week_report_sent_with_spreadsheet(agent):
    out = agent.invoke("/relatorio semana enviar gestor@empresa.com")
    assert out.startswith("✅") and len(FakeSMTP.sent) == 1
    draft = agent.seen[0]
    assert draft.to == ["gestor@empresa.com"] and draft.subject.startswith("Relatório de semana de")
    assert draft.subject.endswith("— SupAux")
    assert "**" not in draft.body and "## " not in draft.body and "Tempo de atendimento" in draft.body
    assert draft.attachment_path.endswith(".xlsx") and Path(draft.attachment_path).exists()
    msg, _ = FakeSMTP.sent[0]
    parts = list(msg.iter_attachments())
    assert len(parts) == 1 and parts[0].get_filename().endswith(".xlsx")


def test_month_csv_and_default_recipient(agent):
    agent.settings.email_default_to = "chefe@empresa.com"
    out = agent.invoke(f"/relatorio {datetime.now():%m/%Y} csv enviar")
    assert out.startswith("✅") and agent.seen[-1].to == ["chefe@empresa.com"]
    assert agent.seen[-1].attachment_path.endswith(".csv")


def test_nothing_to_send_and_missing_recipient(agent):
    assert "Nada para enviar" in agent.invoke("/relatorio semana anterior enviar gestor@empresa.com")
    agent.settings.email_default_to = ""
    assert "Informe o destinatário" in agent.invoke("/relatorio semana enviar")
    assert not FakeSMTP.sent
    assert "enviar gestor@empresa.com" in agent.invoke("/relatorio semana")  # a dica aparece


def test_cancelled_by_user(agent):
    agent.confirm_email = lambda d: False
    assert "cancelado" in agent.invoke("/relatorio semana enviar gestor@empresa.com").lower()
    assert not FakeSMTP.sent


def test_docs():
    for doc in ("README.md", "CHANGELOG.md", "docs/manual/index.html"):
        assert "/relatorio semana enviar" in (ROOT / doc).read_text(encoding="utf-8"), doc
