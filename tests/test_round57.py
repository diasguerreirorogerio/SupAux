"""Rodada 57: pausar e continuar a gravação da tela (senhas e dados de cliente ficam fora do vídeo)."""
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


class FakeQtRecorder:
    def __init__(self):
        self.calls = []

    def pause(self):
        self.calls.append("pause")

    def record(self):
        self.calls.append("record")

    def stop(self):
        self.calls.append("stop")


def test_paused_time_does_not_count(app, tmp_path, monkeypatch):
    from gui import screen_recorder

    clock = [100.0]
    monkeypatch.setattr(screen_recorder.time, "monotonic", lambda: clock[0])
    rec = screen_recorder.ScreenRecorder(tmp_path)
    qt = FakeQtRecorder()
    rec._recorder, rec._began = qt, clock[0]  # gravando desde t=100
    changes = []
    rec.paused_changed.connect(changes.append)
    clock[0] = 130.0
    rec.pause()
    rec.pause()  # pausar de novo não conta outra pausa
    assert rec.paused and rec.pauses == 1 and qt.calls == ["pause"]
    clock[0] = 400.0  # 270 s pausada
    assert int(rec._recorded()) == 30
    rec.resume()
    clock[0] = 445.0
    assert int(rec._recorded()) == 75 and not rec.paused
    assert qt.calls == ["pause", "record"] and changes == [True, False]
    rec.toggle_pause()
    assert rec.paused and rec.pauses == 2
    rec.stop()
    rec.resume()  # depois de pedir para parar, não volta a gravar
    assert qt.calls[-1] == "stop" and rec.paused
    rec._recorder = None


def test_pause_without_recording_does_nothing(app, tmp_path):
    from gui.screen_recorder import ScreenRecorder

    rec = ScreenRecorder(tmp_path)
    rec.pause()
    rec.resume()
    rec.toggle_pause()
    assert not rec.paused and rec.pauses == 0


def test_chat_pause_button_and_message(app, tmp_path):
    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    chat = ChatWindow(EchoAgent())
    try:
        assert chat.pause_btn.isHidden()  # só aparece enquanto grava
        events = []
        chat.recording_paused.connect(events.append)
        chat.recorder._paused, chat.recorder._seconds = True, 42
        chat._on_recording_paused(True)
        assert chat.pause_btn.text() == "▶" and chat.record_btn.text() == "⏹ 0:42 ⏸"
        chat.recorder._paused = False
        chat._on_recording_paused(False)
        assert chat.pause_btn.text() == "⏸" and chat.record_btn.text() == "⏹ 0:42"
        assert events == [True, False]
        chat.recorder.last_pauses = 2
        chat._on_recording_finished(str(tmp_path / "v.mp4"), 42, 100_000, False)
        assert "2 pausa(s), trechos pausados ficaram fora do vídeo" in chat._bubbles[-1].raw_text
        assert chat.pause_btn.isHidden() and chat.pause_btn.text() == "⏸"
    finally:
        chat.shutdown()
        chat.deleteLater()


def test_tray_menu_and_docs():
    tray = (ROOT / "gui" / "tray_app.py").read_text(encoding="utf-8")
    assert 'QAction("Pausar gravação", menu)' in tray and '"Continuar gravação"' in tray
    assert "⏸ Gravação pausada" in tray
    for doc in ("README.md", "docs/manual/index.html", "CHANGELOG.md"):
        assert "Pausar gravação" in (ROOT / doc).read_text(encoding="utf-8"), doc


# ------------------- de verdade: o trecho pausado fica fora do arquivo ------------------- #
SCRIPT = r'''
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[2])
from PyQt6.QtCore import QTimer, QUrl
from PyQt6.QtWidgets import QApplication, QLabel
from gui.screen_recorder import ScreenRecorder

app = QApplication(sys.argv[:1])
w = QLabel("x"); w.resize(320, 120); w.show()
tick = QTimer(); tick.timeout.connect(lambda: w.setText(f"SupAux {time.monotonic():.2f}")); tick.start(100)
rec = ScreenRecorder(Path(sys.argv[1]))
stop_paused = sys.argv[3] == "parar-pausada"
result = []
rec.finished.connect(lambda p, s, b, auto: (result.append((p, s, rec.last_pauses)), app.quit()))
rec.failed.connect(lambda m: (print("FALHOU", m), app.quit()))
QTimer.singleShot(200, rec.start)
QTimer.singleShot(1700, rec.pause)            # ~1,5 s gravado
if stop_paused:
    QTimer.singleShot(4700, rec.stop)         # para ainda pausada
else:
    QTimer.singleShot(4700, rec.resume)       # 3 s pausada
    QTimer.singleShot(6200, rec.stop)         # mais ~1,5 s
QTimer.singleShot(40000, app.quit)
app.exec()
if not result:
    sys.exit(4)
path, seconds, pauses = result[0]
from PyQt6 import QtMultimedia as m
player = m.QMediaPlayer(); player.setSource(QUrl.fromLocalFile(path))
end = time.monotonic() + 10
while time.monotonic() < end and player.duration() <= 0:
    app.processEvents(); time.sleep(0.02)
print("OK", seconds, pauses, player.duration())
'''


@pytest.mark.parametrize("mode, expected_s", [("retomar", 3.0), ("parar-pausada", 1.5)])
def test_real_recording_leaves_the_pause_out(tmp_path, mode, expected_s):
    pytest.importorskip("PyQt6.QtMultimedia")
    env, xvfb = _recording_env()
    script = tmp_path / "pausa.py"
    script.write_text(SCRIPT, encoding="utf-8")
    try:
        done = subprocess.run([sys.executable, str(script), str(tmp_path / "g"), str(ROOT), mode],
                              env=env, capture_output=True, text=True, timeout=120)
    finally:
        if xvfb is not None:
            xvfb.terminate()
            xvfb.wait(10)
    assert done.returncode == 0, done.stdout + done.stderr[-3000:]
    line = next(ln for ln in done.stdout.splitlines() if ln.startswith("OK "))
    _, seconds, pauses, duration_ms = line.split()
    assert pauses == "1", line
    # sem a pausa de 3 s: o arquivo e o contador ficam perto do tempo realmente gravado
    assert abs(int(duration_ms) / 1000 - expected_s) < 1.0, line
    assert abs(int(seconds) - expected_s) <= 1.0, line
