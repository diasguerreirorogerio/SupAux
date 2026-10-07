"""Gravação da tela em vídeo (MP4), com o módulo de multimídia do próprio Qt (sem programa extra).

Grava a tela onde está o mouse, a 10 quadros por segundo e cerca de 1,2 Mbit/s (uns 5 MB por minuto),
sem áudio. Pode ser pausada (para digitar uma senha ou abrir uma tela com dados de cliente) e
retomada no mesmo arquivo. Para sozinha depois de `max_seconds` gravados (o tempo pausado não conta). O estado do gravador do Qt é consultado de tempos em
tempos (no PyQt6 os sinais do QMediaRecorder não conectam), e o que importa sai pelos sinais desta classe.
"""
from __future__ import annotations

import time
from pathlib import Path

from PyQt6.QtCore import QCoreApplication, QObject, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QCursor, QGuiApplication

from core import recordings

FRAME_RATE = 10
BIT_RATE = 1_200_000
MAX_SECONDS = 10 * 60
POLL_MS = 250
STOP_TIMEOUT_S = 15


def _multimedia():
    try:
        from PyQt6 import QtMultimedia
    except ImportError:
        return None
    return QtMultimedia


def choose_codec(m, codecs) -> object | None:
    """H.264 quando o sistema tem (arquivo menor e abre em tudo); senão MPEG-4, que também abre no Windows."""
    for wanted in (m.QMediaFormat.VideoCodec.H264, m.QMediaFormat.VideoCodec.MPEG4):
        if wanted in codecs:
            return wanted
    return None


def capturable_windows(exclude: str = "") -> list:
    """Janelas abertas que dá para gravar sozinhas (lista vazia se o sistema não oferece)."""
    m = _multimedia()
    if m is None:
        return []
    try:
        windows = m.QWindowCapture.capturableWindows()
    except Exception:  # noqa: BLE001 - recurso opcional do sistema
        return []
    return [w for w in windows if w.isValid() and w.description().strip()
            and (not exclude or w.description().strip() != exclude)]


def availability() -> tuple[bool, str]:
    """(dá para gravar?, codificador ou o motivo)."""
    m = _multimedia()
    if m is None:
        return False, "o módulo de vídeo do Qt não está disponível neste computador"
    fmt = m.QMediaFormat(m.QMediaFormat.FileFormat.MPEG4)
    codec = choose_codec(m, fmt.supportedVideoCodecs(m.QMediaFormat.ConversionMode.Encode))
    if codec is None:
        return False, "nenhum codificador de vídeo MP4 disponível"
    return True, codec.name


class ScreenRecorder(QObject):
    started = pyqtSignal(str)             # caminho do arquivo
    paused_changed = pyqtSignal(bool)     # True = pausada
    elapsed = pyqtSignal(int)             # segundos gravados
    finished = pyqtSignal(str, int, int, bool)  # caminho, segundos, bytes, parou sozinha (limite)?
    failed = pyqtSignal(str)

    def __init__(self, folder: Path = recordings.RECORDINGS_DIR, max_seconds: int = MAX_SECONDS,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.folder = Path(folder)
        self.max_seconds = max_seconds
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._poll)
        self._reset()

    def _reset(self) -> None:
        self._capture = self._session = self._recorder = None
        self._path: Path | None = None
        self._began = 0.0      # início do trecho que está sendo gravado agora
        self._banked = 0.0     # segundos gravados nos trechos anteriores às pausas
        self._paused = False
        self.pauses = 0
        self._seconds = 0
        self._stop_requested_at = 0.0
        self._auto_stopped = False

    @property
    def recording(self) -> bool:
        return self._recorder is not None

    last_pauses = 0  # quantas pausas teve a última gravação concluída
    target = ""  # título da janela gravada ("" = tela inteira)
    window_lost = False  # a janela gravada fechou e a gravação parou ali

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def seconds(self) -> int:
        return self._seconds

    def start(self, screen=None, window=None) -> Path | None:
        """Grava a tela (a do mouse, se `screen` não vier) ou só a janela `window` (QCapturableWindow)."""
        if self.recording:
            return self._path
        self.window_lost = False
        ok, detail = availability()
        if not ok:
            self.failed.emit(f"Não dá para gravar a tela neste computador: {detail}.")
            return None
        m = _multimedia()
        if window is None:
            screen = screen or QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
            if screen is None:
                self.failed.emit("Nenhuma tela encontrada para gravar.")
                return None
        path = recordings.new_path(self.folder)
        fmt = m.QMediaFormat(m.QMediaFormat.FileFormat.MPEG4)
        fmt.setVideoCodec(choose_codec(m, fmt.supportedVideoCodecs(m.QMediaFormat.ConversionMode.Encode)))
        session = m.QMediaCaptureSession()
        if window is None:
            capture = m.QScreenCapture()
            capture.setScreen(screen)
            session.setScreenCapture(capture)
            self.target = ""
        else:
            capture = m.QWindowCapture()
            capture.setWindow(window)
            session.setWindowCapture(capture)
            self.target = window.description().strip()
        recorder = m.QMediaRecorder()
        session.setRecorder(recorder)
        recorder.setMediaFormat(fmt)
        recorder.setVideoFrameRate(FRAME_RATE)
        recorder.setVideoBitRate(BIT_RATE)
        recorder.setEncodingMode(m.QMediaRecorder.EncodingMode.AverageBitRateEncoding)
        recorder.setQuality(m.QMediaRecorder.Quality.NormalQuality)
        recorder.setOutputLocation(QUrl.fromLocalFile(str(path.resolve())))
        self._capture, self._session, self._recorder, self._path = capture, session, recorder, path
        self._began = time.monotonic()
        capture.setActive(True)
        recorder.record()
        self._timer.start()
        self.started.emit(str(path))
        return path

    def _recorded(self) -> float:
        return self._banked + (0.0 if self._paused else time.monotonic() - self._began)

    def pause(self) -> None:
        if not self.recording or self._paused or self._stop_requested_at:
            return
        self._banked = self._recorded()
        self._paused = True
        self.pauses += 1
        self._recorder.pause()
        self.paused_changed.emit(True)

    def resume(self) -> None:
        if not self.recording or not self._paused or self._stop_requested_at:
            return
        self._began = time.monotonic()
        self._paused = False
        self._recorder.record()
        self.paused_changed.emit(False)

    def toggle_pause(self) -> None:
        self.resume() if self._paused else self.pause()

    def stop(self) -> None:
        if not self.recording or self._stop_requested_at:
            return
        self._stop_requested_at = time.monotonic()
        self._recorder.stop()

    def stop_and_wait(self, timeout_s: float = 5.0) -> None:
        """Para e espera o arquivo ser fechado (ao sair do SupAux no meio de uma gravação)."""
        if not self.recording:
            return
        self.stop()
        deadline = time.monotonic() + timeout_s
        while self.recording and time.monotonic() < deadline:
            QCoreApplication.processEvents()
            self._poll()
            time.sleep(0.05)

    def _poll(self) -> None:
        if not self.recording:
            self._timer.stop()
            return
        m = _multimedia()
        if self.target and not self._stop_requested_at and \
                self._capture.error() != type(self._capture.error())(0):
            # a janela gravada fechou (ou sumiu): salva o que foi gravado até ali
            self.window_lost = True
            self.stop()
        for source in (self._recorder,) if self.target else (self._recorder, self._capture):
            if source.error() != type(source.error())(0):  # NoError é o valor 0 nas duas classes
                self._abort(f"A gravação falhou: {source.errorString() or source.error().name}.")
                return
        if not self._stop_requested_at:
            self._seconds = int(self._recorded())
            self.elapsed.emit(self._seconds)
            if self._seconds >= self.max_seconds:
                self._auto_stopped = True
                self.stop()
            return
        if self._recorder.recorderState() == m.QMediaRecorder.RecorderState.StoppedState:
            self._finish()
        elif time.monotonic() - self._stop_requested_at > STOP_TIMEOUT_S:
            self._abort("A gravação não terminou de ser salva a tempo.")

    def _finish(self) -> None:
        self._timer.stop()
        location = self._recorder.actualLocation().toLocalFile() or str(self._path)
        seconds, auto = max(self._seconds, 1), self._auto_stopped
        self.last_pauses = self.pauses
        self._capture.setActive(False)
        self._reset()
        path = Path(location)
        size = path.stat().st_size if path.exists() else 0
        if size == 0:
            self.failed.emit("A gravação terminou, mas o arquivo ficou vazio.")
            return
        self.finished.emit(str(path), seconds, size, auto)

    def _abort(self, message: str) -> None:
        self._timer.stop()
        try:
            if self._recorder is not None:
                self._recorder.stop()
            if self._capture is not None:
                self._capture.setActive(False)
        finally:
            self._reset()
        self.failed.emit(message)
