"""v0.85.0: OCR local dos prints com o Tesseract (opcional) no modo offline."""
import sys
import shutil
import subprocess
from pathlib import Path

import pytest

import core.agent as agent_mod
from core import ocr
from core.config import PERSONAL_FIELDS, AppSettings


class FakeRun:
    """Imita o subprocess.run do Tesseract e registra as chamadas."""

    def __init__(self, text="ERRO 1045: conta bloqueada\n\n|\n", langs="eng\nosd\npor\n", code=0, fail=None):
        self.calls, self.text, self.langs, self.code, self.fail = [], text, langs, code, fail

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        if self.fail:
            raise self.fail
        if "--list-langs" in args:
            out = f'List of available languages in "/x" (3):\n{self.langs}'
        elif "--version" in args:
            out = "tesseract 5.3.4\n leptonica-1.82.0\n"
        else:
            assert Path(args[1]).read_bytes() == b"PNG"  # a imagem foi gravada para o Tesseract ler
            out = self.text
        return subprocess.CompletedProcess(args, self.code, out.encode("utf-8"), b"falhou" if self.code else b"")


def which_none(name):
    return None


# ---------------------------------- encontrar ---------------------------------- #
def test_find_configured_file_and_folder(tmp_path):
    exe = tmp_path / ("tesseract.exe" if sys.platform == "win32" else "tesseract")
    exe.write_text("")
    assert ocr.find_tesseract(str(exe), which_none, env={}) == str(exe)
    assert ocr.find_tesseract(f'"{exe}"', which_none, env={}) == str(exe)  # aspas copiadas do Explorer
    assert ocr.find_tesseract(str(tmp_path), which_none, env={}) == str(exe)  # pasta de instalação


def test_find_on_path_and_windows_folders(tmp_path):
    assert ocr.find_tesseract("", lambda name: "/usr/bin/tesseract", env={}) == "/usr/bin/tesseract"
    exe = tmp_path / "Tesseract-OCR" / "tesseract.exe"
    exe.parent.mkdir()
    exe.write_text("")
    assert ocr.find_tesseract("", which_none, env={"ProgramFiles": str(tmp_path)}) == str(exe)
    assert ocr.find_tesseract("", which_none, env={}) is None
    assert ocr.find_tesseract(str(tmp_path / "nada.exe"), which_none, env={}) is None


# ------------------------------------- ler ------------------------------------- #
def test_languages_and_version():
    run = FakeRun()
    assert ocr.languages("tess", run) == ["por", "eng"]
    assert ocr.languages("tess", FakeRun(langs="osd\n")) == []
    assert ocr.version("tess", run) == "5.3.4"
    assert ocr.languages("tess", FakeRun(fail=OSError("sem programa"))) == []


def test_extract_cleans_and_uses_languages():
    run = FakeRun()
    assert ocr.extract(b"PNG", "tess", ["por", "eng"], run) == "ERRO 1045: conta bloqueada"
    args, kwargs = run.calls[-1]
    assert args[0] == "tess" and args[2] == "stdout" and args[-2:] == ["-l", "por+eng"]
    assert kwargs["timeout"] == ocr.TIMEOUT and kwargs["capture_output"] is True


def test_extract_failures_return_empty():
    assert ocr.extract(b"PNG", "tess", [], FakeRun(code=1)) == ""
    assert ocr.extract(b"PNG", "tess", [], FakeRun(fail=subprocess.TimeoutExpired("tess", 40))) == ""


def test_read_images_missing_and_present():
    assert ocr.read_images([b"PNG"], "", FakeRun(), which_none) == ("", "missing")
    text, problem = ocr.read_images([b"PNG"] * 6, "", FakeRun(), lambda n: "/usr/bin/tesseract")
    assert problem == "" and text.count("ERRO 1045") == ocr.MAX_IMAGES


def test_query_and_quote():
    assert ocr.query_from("a\nb   c") == "a b c"
    assert len(ocr.query_from("x" * 5000)) == ocr.MAX_QUERY
    assert ocr.quoted("linha 1\nlinha 2") == "> linha 1\n> linha 2"
    assert ocr.quoted("palavra " * 200).endswith("…")


# ---------------------------------- diagnóstico ---------------------------------- #
def test_diagnostic_states():
    ok, msg = ocr.diagnostic("", FakeRun(), which_none)
    assert ok is None and "não instalado" in msg
    ok, msg = ocr.diagnostic("C:/nao/existe/tesseract.exe", FakeRun(), which_none)
    assert ok is False and "não encontrei" in msg
    ok, msg = ocr.diagnostic("", FakeRun(), lambda n: "/usr/bin/tesseract")
    assert ok is True and msg.startswith("Tesseract 5.3.4 encontrado (português, inglês)")
    ok, msg = ocr.diagnostic("", FakeRun(langs="osd\n"), lambda n: "/usr/bin/tesseract")
    assert ok is True and "sem os idiomas" in msg


def test_diagnostics_report_has_the_line(workdir, no_openai_key, monkeypatch):
    monkeypatch.setattr(agent_mod.ocr, "find_tesseract", lambda *a, **k: None)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "Leitura de prints sem IA (OCR)" in agent.invoke("/diagnostico")


# ------------------------------------ no chat ------------------------------------ #
def test_offline_print_is_read_and_searched(workdir, no_openai_key, monkeypatch):
    monkeypatch.setattr(agent_mod.ocr, "read_images", lambda images, configured="": ("ERRO 1045 conta bloqueada", ""))
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    reply = agent.invoke("", images=[b"PNG"])
    assert "🔎 **Texto lido do print**" in reply and "> ERRO 1045 conta bloqueada" in reply
    assert "manual_login.md" in reply  # o texto lido foi buscado na base


def test_offline_print_without_text(workdir, no_openai_key, monkeypatch):
    monkeypatch.setattr(agent_mod.ocr, "read_images", lambda images, configured="": ("", ""))
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "Não consegui ler texto no print" in agent.invoke("", images=[b"PNG"])


def test_offline_print_without_tesseract_explains(workdir, no_openai_key, monkeypatch):
    monkeypatch.setattr(agent_mod.ocr, "find_tesseract", lambda *a, **k: None)
    reply = agent_mod.build_agent(AppSettings(save_history=False)).invoke("erro 1045", images=[b"PNG"])
    assert "Sem IA não consigo ler imagens" in reply and "Tesseract" in reply and "manual_login.md" in reply


# --------------------------------- configurações --------------------------------- #
def test_setting_is_personal_and_in_dialog(app):
    assert AppSettings().ocr_tesseract_path == "" and "ocr_tesseract_path" in PERSONAL_FIELDS
    from gui.settings_dialog import SettingsDialog

    dlg = SettingsDialog(AppSettings(ocr_tesseract_path="C:/Tesseract-OCR"))
    assert dlg.ocr_path.text() == "C:/Tesseract-OCR"
    dlg.ocr_path.setText('  "D:/ocr/tesseract.exe"  ')
    assert dlg._form_settings().ocr_tesseract_path == "D:/ocr/tesseract.exe"


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


# ------------------------------ Tesseract de verdade ------------------------------ #
@pytest.mark.skipif(shutil.which("tesseract") is None, reason="Tesseract não instalado")
def test_real_tesseract_reads_a_print(app):
    from PyQt6.QtCore import QBuffer, QIODevice, Qt
    from PyQt6.QtGui import QColor, QFont, QImage, QPainter

    image = QImage(900, 120, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.setPen(QColor("black"))
    painter.setFont(QFont("DejaVu Sans", 28))
    painter.drawText(image.rect(), Qt.AlignmentFlag.AlignCenter, "ERRO 1045 conta bloqueada")
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    text, problem = ocr.read_images([bytes(buffer.data())])
    assert problem == "" and "1045" in text and "bloqueada" in text.lower()
