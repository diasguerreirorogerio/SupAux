"""Rodada 58: gravações por e-mail (anexo de vídeo) e o comando /gravacoes."""
import os
import struct
from pathlib import Path

import pytest

from core import recordings
from tests.test_email import CFG, FakeSMTP
from tools import email_tools as mail

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def smtp(monkeypatch):
    import smtplib

    FakeSMTP.sent = []
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)


def box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(payload), kind) + payload


def fake_mp4(path: Path, seconds: float, version: int = 0, size_pad: int = 0) -> Path:
    timescale = 1000
    if version == 1:
        mvhd = bytes([1, 0, 0, 0]) + struct.pack(">QQIQ", 0, 0, timescale, int(seconds * timescale))
    else:
        mvhd = bytes([0, 0, 0, 0]) + struct.pack(">IIII", 0, 0, timescale, int(seconds * timescale))
    data = box(b"ftyp", b"isom" + b"\0" * 4) + box(b"mdat", b"\0" * size_pad) + \
        box(b"moov", box(b"mvhd", mvhd + b"\0" * 80))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


# ----------------------------------- duração do MP4 ----------------------------------- #
def test_mp4_duration_reads_the_header(tmp_path):
    assert recordings.mp4_duration(fake_mp4(tmp_path / "a.mp4", 75.5)) == pytest.approx(75.5)
    assert recordings.mp4_duration(fake_mp4(tmp_path / "b.mp4", 3600, version=1)) == 3600
    (tmp_path / "ruim.mp4").write_bytes(b"isto nao e um video")
    assert recordings.mp4_duration(tmp_path / "ruim.mp4") is None
    assert recordings.mp4_duration(tmp_path / "nao-existe.mp4") is None


def test_describe_helpers():
    assert recordings.describe_duration(75.6) == "1 min 16 s"
    assert recordings.describe_size(512) == "1 KB" and recordings.describe_size(3 * 1024 * 1024) == "3,0 MB"


# --------------------------------------- /gravacoes --------------------------------------- #
@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "gravacoes"
    for n, (name, secs) in enumerate([("2026-10-01_090000.mp4", 30), ("2026-10-07_143005.mp4", 95)]):
        path = fake_mp4(folder / name, secs, size_pad=2000)
        os.utime(path, (1_000_000 + n * 100, 1_000_000 + n * 100))
    return folder


def test_report_lists_newest_first_with_duration(folder, tmp_path):
    text = recordings.command("", folder)
    assert "Gravações da tela (2" in text
    first, second = text.index("2026-10-07_143005.mp4"), text.index("2026-10-01_090000.mp4")
    assert first < second  # nº 1 é a mais recente
    assert "| 1 | [2026-10-07_143005.mp4](file:///" in text and "1 min 35 s" in text and "30 s" in text
    assert "Nenhuma gravação" in recordings.command("", tmp_path / "vazia")


def test_delete_and_bad_numbers(folder):
    assert "Não há gravação nº 9" in recordings.command("apagar 9", folder)
    assert "Não há gravação nº x" in recordings.command("apagar x", folder)
    assert "Uso:" in recordings.command("tocar 1", folder)
    assert "apagada" in recordings.command("apagar 1", folder)
    assert not (folder / "2026-10-07_143005.mp4").exists() and (folder / "2026-10-01_090000.mp4").exists()


def test_send_builds_subject_from_the_file_date(folder):
    calls = []
    send = lambda path, to, subject: calls.append((path.name, to, subject)) or "enviado"  # noqa: E731
    assert recordings.command("enviar 1 ana@empresa.com", folder, send) == "enviado"
    assert calls[-1] == ("2026-10-07_143005.mp4", "ana@empresa.com", "Gravação da tela - 07/10/2026 14:30")
    recordings.command("enviar 2 ana@empresa.com |  Erro   no caixa ", folder, send)
    assert calls[-1] == ("2026-10-01_090000.mp4", "ana@empresa.com", "Erro no caixa")
    assert "Informe o destinatário" in recordings.command("enviar 1", folder, send)


# ------------------------------------ anexo no e-mail ------------------------------------ #
def test_video_goes_as_mp4_attachment(tmp_path):
    video = fake_mp4(tmp_path / "2026-10-07_143005.mp4", 10, size_pad=5000)
    draft = mail.EmailDraft(["ana@empresa.com"], "Gravação", "corpo", attachment_path=str(video))
    assert mail.send_email(draft, CFG, lambda d: True).startswith("✅")
    msg, _ = FakeSMTP.sent[-1]
    parts = [p for p in msg.iter_attachments()]
    assert len(parts) == 1 and parts[0].get_content_type() == "video/mp4"
    assert parts[0].get_filename() == video.name and parts[0].get_content() == video.read_bytes()


def test_attachment_limits(tmp_path, monkeypatch):
    missing = mail.EmailDraft(["ana@empresa.com"], "x", "y", attachment_path=str(tmp_path / "sumiu.mp4"))
    assert "anexo não encontrado" in mail.send_email(missing, CFG, lambda d: True)
    big = fake_mp4(tmp_path / "grande.mp4", 10, size_pad=3000)
    monkeypatch.setattr(mail, "MAX_ATTACHMENT_BYTES", 1000)
    out = mail.send_email(mail.EmailDraft(["ana@empresa.com"], "x", "y", attachment_path=str(big)),
                          CFG, lambda d: True)
    assert "Grave um trecho menor" in out and not FakeSMTP.sent


def test_agent_command_sends_with_confirmation(tmp_path, monkeypatch):
    from core import agent as agent_mod
    from core.config import AppSettings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    fake_mp4(tmp_path / "data" / "gravacoes" / "2026-10-07_143005.mp4", 12, size_pad=100)
    agent = agent_mod.build_agent(AppSettings(save_history=False, smtp_host="smtp.empresa.com",
                                              smtp_from="bot@empresa.com"))
    seen = []
    agent.confirm_email = lambda d: seen.append(d) or True
    assert "/gravacoes" in agent.command_names()
    assert "2026-10-07_143005.mp4" in agent.invoke("/gravacoes")
    out = agent.invoke("/gravacoes enviar 1 ana@empresa.com")
    assert out.startswith("✅") and seen[0].attachment_path.endswith("2026-10-07_143005.mp4")
    assert seen[0].subject == "Gravação da tela - 07/10/2026 14:30"


def test_docs_mention_the_feature():
    for doc in ("README.md", "docs/manual/index.html", "CHANGELOG.md"):
        assert "/gravacoes enviar" in (ROOT / doc).read_text(encoding="utf-8"), doc
