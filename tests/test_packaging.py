from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("name", ["requirements.txt", "requirements-dev.txt"])
def test_requirements_are_ascii_so_pip_works_on_windows(name):
    # No Windows o pip decodifica o arquivo com a codificação regional (cp1252):
    # um acento em UTF-8 (ex.: "Í" = 0xC3 0x8D) quebra a instalação.
    raw = (ROOT / name).read_bytes()
    non_ascii = sorted({chr(b) for b in raw if b > 127})
    assert not non_ascii, f"{name} contém bytes não-ASCII: {non_ascii}"
