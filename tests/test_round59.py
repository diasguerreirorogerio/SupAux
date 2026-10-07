"""Rodada 59: gravar só uma janela e atalho global de pausa (só enquanto grava)."""
import subprocess
import sys

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from tests.test_round56 import ROOT, _recording_env  # noqa: E402


@pytest.fixture(scope="module")
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


class FakeWindow:
    def __init__(self, title, valid=True):
        self.title, self.valid = title, valid

    def description(self):
        return self.title

    def isValid(self):
        return self.valid


def test_capturable_windows_filters_own_and_untitled(monkeypatch):
    from gui import screen_recorder

    class WindowCapture:
        @staticmethod
        def capturableWindows():
            return [FakeWindow("SupAux"), FakeWindow("  "), FakeWindow("ERP do cliente"),
                    FakeWindow("Fechada", valid=False)]

    class M:
        QWindowCapture = WindowCapture

    monkeypatch.setattr(screen_recorder, "_multimedia", lambda: M)
    names = [w.description() for w in screen_recorder.capturable_windows(exclude="SupAux")]
    assert names == ["ERP do cliente"]
    monkeypatch.setattr(screen_recorder, "_multimedia", lambda: None)
    assert screen_recorder.capturable_windows() == []


def test_chat_explains_when_window_recording_is_not_offered(app, monkeypatch):
    from gui import chat_window
    from tests.test_gui import EchoAgent

    monkeypatch.setattr(chat_window, "capturable_windows", lambda exclude="": [])
    chat = chat_window.ChatWindow(EchoAgent())
    try:
        chat.start_window_recording()
        assert "não permite gravar uma janela sozinha" in chat._bubbles[-1].raw_text
        assert not chat.recorder.recording
    finally:
        chat.shutdown()
        chat.deleteLater()


def test_chat_records_the_chosen_window(app, monkeypatch, tmp_path):
    from gui import chat_window
    from tests.test_gui import EchoAgent

    windows = [FakeWindow("Bloco de notas"), FakeWindow("ERP do cliente")]
    monkeypatch.setattr(chat_window, "capturable_windows", lambda exclude="": windows)
    monkeypatch.setattr(chat_window.QInputDialog, "getItem",
                        staticmethod(lambda *a, **k: ("ERP do cliente", True)))
    singles = []
    monkeypatch.setattr(chat_window.QTimer, "singleShot", staticmethod(lambda ms, fn: singles.append(fn)))
    chat = chat_window.ChatWindow(EchoAgent())
    try:
        started = []

        def fake_start(screen=None, window=None):
            started.append(window)
            chat.recorder.target = window.description()
            return tmp_path / "v.mp4"

        monkeypatch.setattr(chat.recorder, "start", fake_start)
        notices = []
        chat.recording_notice.connect(notices.append)
        chat.start_window_recording()
        singles[-1]()  # o chat some e a gravação começa
        assert started == [windows[1]] and "Gravando a janela “ERP do cliente”" in notices[-1]
        chat.recorder.window_lost = True
        chat._on_recording_finished(str(tmp_path / "v.mp4"), 20, 50_000, False)
        text = chat._bubbles[-1].raw_text
        assert "só a janela “ERP do cliente”" in text and "a janela foi fechada" in text
    finally:
        chat.recorder.target, chat.recorder.window_lost = "", False
        chat.shutdown()
        chat.deleteLater()


def test_pause_hotkey_setting_and_wiring():
    from core.config import AppSettings
    from gui import tray_app

    assert AppSettings().record_pause_hotkey == "<ctrl>+<alt>+p"
    assert "record_pause_hotkey" in tray_app._UI_ONLY_FIELDS
    source = (ROOT / "gui" / "tray_app.py").read_text(encoding="utf-8")
    # o atalho existe só durante a gravação: registra ao começar, solta ao terminar e ao sair
    assert "if on and combination and self.pause_hotkey.register(combination)" in source
    assert source.count("self.pause_hotkey.unregister()") == 2
    dialog = (ROOT / "gui" / "settings_dialog.py").read_text(encoding="utf-8")
    assert "record_pause_hotkey=self.record_pause_hotkey.text().strip()" in dialog


def test_docs_mention_the_features():
    for doc in ("README.md", "docs/manual/index.html", "CHANGELOG.md"):
        text = (ROOT / doc).read_text(encoding="utf-8")
        assert "Gravar só uma janela" in text and "Ctrl+Alt+P" in text, doc


# ------------------ de verdade: gravar só uma janela (Windows) ------------------ #
SCRIPT = r'''
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[2])
from PyQt6.QtCore import QTimer, QUrl
from PyQt6.QtWidgets import QApplication, QLabel
from gui.screen_recorder import ScreenRecorder, capturable_windows

app = QApplication(sys.argv[:1])
app.setQuitOnLastWindowClosed(False)
w = QLabel("x"); w.setWindowTitle("Janela do cliente SupAux teste"); w.resize(420, 260); w.show()
tick = QTimer(); tick.timeout.connect(lambda: w.setText(f"{time.monotonic():.2f}")); tick.start(100)
close_it = sys.argv[3] == "fechar"
result = []
rec = ScreenRecorder(Path(sys.argv[1]))
rec.finished.connect(lambda p, s, b, auto: (result.append(p), app.quit()))
rec.failed.connect(lambda m: (print("FALHOU", m, flush=True), app.quit()))

def go():
    names = [x.description() for x in capturable_windows()]
    print("JANELAS", names, flush=True)
    target = next((x for x in capturable_windows() if x.description() == "Janela do cliente SupAux teste"), None)
    if target is None:
        print("SEM-JANELA", flush=True); app.quit(); return
    rec.start(window=target)
    if close_it:
        QTimer.singleShot(1500, w.close)
    else:
        QTimer.singleShot(2000, rec.stop)

QTimer.singleShot(800, go)
QTimer.singleShot(40000, app.quit)
app.exec()
if not result:
    sys.exit(4)
from PyQt6 import QtMultimedia as m
player, sink, frames = m.QMediaPlayer(), m.QVideoSink(), []
player.setVideoSink(sink)
sink.videoFrameChanged.connect(lambda f: frames.append((f.width(), f.height())))
player.setSource(QUrl.fromLocalFile(result[0])); player.play()
end = time.monotonic() + 10
while time.monotonic() < end and (len(frames) < 3 or player.duration() <= 0):
    app.processEvents(); time.sleep(0.02)
print("OK", rec.target, rec.window_lost, player.duration(), len(frames), frames[:1], flush=True)
'''


@pytest.mark.parametrize("mode", ["parar", "fechar"])
def test_real_window_recording(tmp_path, mode):
    pytest.importorskip("PyQt6.QtMultimedia")

    if sys.platform != "win32":
        pytest.skip("gravar uma janela sozinha: o Qt oferece no Windows (no Linux não lista janelas)")
    env, xvfb = _recording_env()
    script = tmp_path / "janela.py"
    script.write_text(SCRIPT, encoding="utf-8")
    done = subprocess.run([sys.executable, str(script), str(tmp_path / "g"), str(ROOT), mode],
                          env=env, capture_output=True, text=True, timeout=120)
    out = done.stdout + done.stderr[-3000:]
    assert done.returncode == 0 and "OK " in done.stdout, out
    line = next(ln for ln in done.stdout.splitlines() if ln.startswith("OK "))
    assert "Janela do cliente SupAux teste" in line, line
    assert (" True " in line) == (mode == "fechar"), line  # janela fechada → para e salva até ali
    frames = int(line.split("[")[0].split()[-1])
    assert frames >= 3, line
