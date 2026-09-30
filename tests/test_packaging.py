from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("name", ["requirements.txt", "requirements-dev.txt",
                                  "instalar.bat", "scripts/criar_atalho.ps1"])
def test_windows_facing_files_are_ascii(name):
    # No Windows o pip decodifica o arquivo com a codificação regional (cp1252):
    # um acento em UTF-8 (ex.: "Í" = 0xC3 0x8D) quebra a instalação.
    raw = (ROOT / name).read_bytes()
    non_ascii = sorted({chr(b) for b in raw if b > 127})
    assert not non_ascii, f"{name} contém bytes não-ASCII: {non_ascii}"


def test_installer_uses_crlf_line_endings():
    # cmd.exe se perde em rótulos/goto quando o .bat tem só LF
    raw = (ROOT / "instalar.bat").read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n")


def test_pyw_launcher_prefers_the_virtualenv():
    text = (ROOT / "SupAux.pyw").read_text(encoding="utf-8")
    assert ".venv" in text and "pythonw.exe" in text
