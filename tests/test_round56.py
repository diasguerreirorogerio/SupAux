"""Rodada 56: gravação da tela em vídeo (⏺ no chat, menu da bandeja, retenção, autoteste)."""
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from core import recordings

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------ core/recordings ------------------------------------ #
def test_new_path_is_dated_and_never_overwrites(tmp_path):
    now = datetime(2026, 10, 7, 14, 5, 9)
    first = recordings.new_path(tmp_path / "g", now)
    assert first.name == "2026-10-07_140509.mp4" and first.parent.is_dir()
    first.write_bytes(b"x")
    second = recordings.new_path(tmp_path / "g", now)
    assert second.name == "2026-10-07_140509_2.mp4"


def test_describe_duration_and_size():
    assert recordings.describe(42, 300 * 1024) == "42 s · 300 KB"
    assert recordings.describe(125, 5 * 1024 * 1024 + 300_000) == "2 min 05 s · 5,3 MB"
    assert recordings.describe(0, 10) == "0 s · 1 KB"


def test_purge_old_follows_history_retention(tmp_path):
    old, new = tmp_path / "antiga.mp4", tmp_path / "nova.mp4"
    for p in (old, new, tmp_path / "anotacao.txt"):
        p.write_bytes(b"x")
    past = (datetime.now() - timedelta(days=40)).timestamp()
    os.utime(old, (past, past))
    os.utime(tmp_path / "anotacao.txt", (past, past))
    assert recordings.purge_old(tmp_path, 0) == 0 and old.exists()  # 0 = nunca apaga
    assert recordings.purge_old(tmp_path, 30) == 1
    assert not old.exists() and new.exists() and (tmp_path / "anotacao.txt").exists()
    assert recordings.list_recordings(tmp_path) == [new]
    assert recordings.list_recordings(tmp_path / "nao-existe") == []


def test_agent_purges_old_recordings_on_startup(tmp_path, monkeypatch):
    from core import agent as agent_mod
    from core.config import AppSettings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    folder = tmp_path / "data" / "gravacoes"
    folder.mkdir(parents=True)
    video = folder / "2020-01-01_100000.mp4"
    video.write_bytes(b"x")
    past = (datetime.now() - timedelta(days=100)).timestamp()
    os.utime(video, (past, past))
    agent = agent_mod.build_agent(AppSettings(save_history=False, history_retention_days=30))
    assert "1 gravação(ões) da tela" in (agent.warmup() or "")
    assert not video.exists()


# -------------------------------------- gravador -------------------------------------- #
qt = pytest.importorskip("PyQt6.QtWidgets")


def test_choose_codec_prefers_h264_then_mpeg4():
    from gui.screen_recorder import choose_codec

    class Codec:
        H264, MPEG4, VP9 = "h264", "mpeg4", "vp9"

    class M:
        class QMediaFormat:
            VideoCodec = Codec

    assert choose_codec(M, ["vp9", "mpeg4", "h264"]) == "h264"
    assert choose_codec(M, ["mpeg4"]) == "mpeg4"
    assert choose_codec(M, ["vp9"]) is None


@pytest.fixture(scope="module")
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


def test_recorder_reports_when_recording_is_impossible(app, tmp_path, monkeypatch):
    from gui import screen_recorder

    monkeypatch.setattr(screen_recorder, "availability", lambda: (False, "sem codificador"))
    rec = screen_recorder.ScreenRecorder(tmp_path)
    failed = []
    rec.failed.connect(failed.append)
    assert rec.start() is None and not rec.recording
    assert failed == ["Não dá para gravar a tela neste computador: sem codificador."]
    rec.stop()  # parar sem gravar não faz nada
    rec.stop_and_wait()


@pytest.fixture
def chat(app):
    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    window = ChatWindow(EchoAgent())
    yield window
    window.shutdown()
    window.deleteLater()


def test_chat_button_and_messages(app, chat, tmp_path):
    changes = []
    chat.recording_changed.connect(changes.append)
    assert chat.record_btn.text() == "⏺"
    chat._on_recording_elapsed(75)
    assert chat.record_btn.text() == "⏹ 1:15"
    video = tmp_path / "pasta com espaço" / "2026-10-07_101010.mp4"
    chat._on_recording_finished(str(video), 75, 2 * 1024 * 1024, True)
    text = chat._bubbles[-1].raw_text
    assert chat.record_btn.text() == "⏺" and changes == [False]
    assert "Gravação salva" in text and "parou sozinha no limite de 10 min" in text
    assert "1 min 15 s · 2,0 MB" in text and "dados de clientes" in text
    assert "pasta%20com%20espa" in text and "file:///" in text  # link clicável, sem quebrar no espaço
    chat._on_recording_failed("A gravação falhou: sem tela.")
    assert chat._bubbles[-1].role == "error" and "sem tela" in chat._bubbles[-1].raw_text


def test_chat_start_shows_reason_when_unavailable(app, chat, monkeypatch):
    from gui import screen_recorder

    monkeypatch.setattr(screen_recorder, "availability", lambda: (False, "teste"))
    chat._begin_recording()
    assert chat.record_btn.text() == "⏺"
    assert "Não dá para gravar a tela" in chat._bubbles[-1].raw_text and chat.isVisible()


def test_tray_menu_and_folders():
    source = (ROOT / "gui" / "tray_app.py").read_text(encoding="utf-8")
    assert 'QAction("Gravar a tela"' in source and '"Parar gravação da tela"' in source
    assert '"Gravações da tela", lambda: _open_folder(RECORDINGS_DIR)' in source
    build = (ROOT / "scripts" / "build_exe.py").read_text(encoding="utf-8")
    assert '"PyQt6.QtMultimedia"' in build  # o exe leva o módulo e o plugin de vídeo
    assert "gravação da tela" in (ROOT / "main.py").read_text(encoding="utf-8")


def test_docs_mention_the_feature():
    for doc in ("README.md", "docs/manual/index.html", "CHANGELOG.md"):
        assert "Gravar a tela" in (ROOT / doc).read_text(encoding="utf-8"), doc


# ------------------------- gravação de verdade (Xvfb ou Windows) ------------------------- #
SCRIPT = r'''
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[2])
from PyQt6.QtCore import QTimer, QUrl
from PyQt6.QtWidgets import QApplication, QLabel
from gui.screen_recorder import ScreenRecorder, availability

app = QApplication(sys.argv[:1])
ok, detail = availability()
if not ok:
    print("INDISPONIVEL", detail); sys.exit(3)
w = QLabel("SupAux gravando"); w.resize(320, 120); w.show()
# No Windows a captura só entrega quadro quando algo muda na tela (como o mouse e as janelas no uso
# real); com a tela parada o vídeo teria 2 quadros. Um contador mantém a tela "viva" no teste.
tick = QTimer(); tick.timeout.connect(lambda: w.setText(f"SupAux gravando {time.monotonic():.2f}"))
tick.start(100)
rec = ScreenRecorder(Path(sys.argv[1]), max_seconds=2)
result = []
rec.finished.connect(lambda p, s, b, auto: (result.append((p, s, b, auto)), app.quit()))
rec.failed.connect(lambda m: (print("FALHOU", m), app.quit()))
QTimer.singleShot(300, rec.start)
QTimer.singleShot(30000, app.quit)
app.exec()
if not result:
    sys.exit(4)
path, seconds, size, auto = result[0]

from PyQt6 import QtMultimedia as m
player, sink, frames = m.QMediaPlayer(), m.QVideoSink(), []
player.setVideoSink(sink)
sink.videoFrameChanged.connect(lambda f: frames.append((f.width(), f.height())))
player.setSource(QUrl.fromLocalFile(path))
player.play()
end = time.monotonic() + 10
while time.monotonic() < end and (len(frames) < 3 or player.duration() <= 0):
    app.processEvents(); time.sleep(0.02)
print("OK", Path(path).name, seconds, size, auto, player.duration(), len(frames), frames[:1])
'''


def _recording_env():
    if sys.platform == "win32":
        return dict(os.environ, QT_QPA_PLATFORM="windows"), None
    xvfb = shutil.which("Xvfb")
    if not xvfb:
        pytest.skip("Xvfb não instalado (gravação real só com tela)")
    display = ":97"
    proc = subprocess.Popen([xvfb, display, "-screen", "0", "1024x768x24", "-nolisten", "tcp"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.0)
    return dict(os.environ, DISPLAY=display, QT_QPA_PLATFORM="xcb"), proc


def test_real_screen_recording_plays_back(tmp_path):
    pytest.importorskip("PyQt6.QtMultimedia")
    env, xvfb = _recording_env()
    script = tmp_path / "gravar.py"
    script.write_text(SCRIPT, encoding="utf-8")
    try:
        done = subprocess.run([sys.executable, str(script), str(tmp_path / "gravacoes"), str(ROOT)],
                              env=env, capture_output=True, text=True, timeout=120)
    finally:
        if xvfb is not None:
            xvfb.terminate()
            xvfb.wait(10)
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    line = next(ln for ln in done.stdout.splitlines() if ln.startswith("OK "))
    _, name, seconds, size, auto, duration, frames, *_ = line.split(" ", 7)
    assert name.endswith(".mp4") and auto == "True"  # parou sozinha no limite de 2 s
    assert int(size) > 10_000 and int(duration) >= 1000 and int(frames) >= 3, line
    # a duração lida direto do cabeçalho (usada no /gravacoes) bate com a do reprodutor
    header = recordings.mp4_duration(tmp_path / "gravacoes" / name)
    assert header is not None and abs(header * 1000 - int(duration)) < 300, (header, line)
