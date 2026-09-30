import smtplib

import pytest

from tools import email_tools as mail

CFG = mail.SmtpConfig("smtp.empresa.com", 587, True, "bot@empresa.com", ["empresa.com"])


class FakeSMTP:
    sent: list = []

    def __init__(self, host, port, timeout=None):
        self.tls = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        self.tls = True

    def login(self, user, password):
        pass

    def send_message(self, msg):
        FakeSMTP.sent.append((msg, self.tls))


@pytest.fixture(autouse=True)
def fake_smtp(monkeypatch):
    FakeSMTP.sent = []
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)


def draft(to="ana@empresa.com", subject="Diagnóstico", **kw):
    return mail.EmailDraft(mail.parse_recipients(to), subject, "corpo", **kw)


def test_sends_after_confirmation_with_starttls():
    seen = []
    out = mail.send_email(draft(), CFG, lambda d: seen.append(d) or True)
    assert out.startswith("✅") and len(seen) == 1
    msg, tls = FakeSMTP.sent[0]
    assert tls and msg["To"] == "ana@empresa.com" and msg["From"] == "bot@empresa.com"


def test_user_can_cancel():
    assert "cancelado" in mail.send_email(draft(), CFG, lambda d: False)
    assert FakeSMTP.sent == []


def test_without_confirmation_callback_nothing_is_sent():
    assert "cancelado" in mail.send_email(draft(), CFG, None)
    assert FakeSMTP.sent == []


@pytest.mark.parametrize("to, subject, expected", [
    ("hacker@evil.com", "x", "domínio não permitido"),
    ("nao-e-email", "x", "endereço inválido"),
    ("", "x", "ao menos um destinatário"),
    (",".join(f"u{i}@empresa.com" for i in range(11)), "x", "máximo"),
    ("ana@empresa.com", "", "assunto vazio"),
    ("ana@empresa.com", "a\nBcc: outro@evil.com", "quebras de linha"),
])
def test_rejects_invalid_drafts_before_asking(to, subject, expected):
    asked = []
    out = mail.send_email(draft(to, subject), CFG, lambda d: asked.append(d) or True)
    assert expected in out and asked == [] and FakeSMTP.sent == []


def test_attachment_is_included():
    mail.send_email(draft(attachment_name="log.txt", attachment_text="histórico"), CFG,
                    lambda d: True)
    msg, _ = FakeSMTP.sent[0]
    names = [p.get_filename() for p in msg.iter_attachments()]
    assert names == ["log.txt"]


def test_parse_recipients_accepts_common_separators():
    assert mail.parse_recipients("a@x.com; b@x.com, c@x.com") == ["a@x.com", "b@x.com", "c@x.com"]
