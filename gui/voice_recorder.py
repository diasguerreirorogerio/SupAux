"""Gravação do microfone para o ditado por voz (🎤), com o módulo de multimídia do próprio Qt.

Grava num arquivo temporário (WAV quando o sistema tem; senão M4A ou MP3, que a transcrição
também aceita), para sozinha em `dictation.MAX_SECONDS` e entrega o caminho pelo sinal
`finished`. Como na gravação da tela, o estado do QMediaRecorder é consultado de tempos em
tempos (no PyQt6 os sinais dele não conectam). Quem recebe o arquivo apaga depois de usar.
"""
from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtSignal

from core import dictation

POLL_MS = 200
STOP_TIMEOUT_S = 10


def _multimedia():
    try:
        from PyQt6 import QtMultimedia
    except ImportError:
        return None
    return QtMultimedia


def choose_format(m):
    """(formato, codec, extensão) aceitos pela transcrição e pelo sistema; None se nenhum."""
    F, C = m.QMediaFormat.FileFormat, m.QMediaFormat.AudioCodec
    for file_format, codec, ext in ((F.Wave, C.Wave, ".wav"), (F.Mpeg4Audio, C.AAC, ".m4a"),
                                    (F.MP3, C.MP3, ".mp3")):
        fmt = m.QMediaFormat(file_format)
        if codec in fmt.supportedAudioCodecs(m.QMediaFormat.ConversionMode.Encode):
            return file_format, codec, ext
    return None


def availability() -> tuple[bool, str]:
    """(dá para gravar do microfone?, motivo quando não dá)."""
    m = _multimedia()
    if m is None:
        return False, "o módulo de áudio do Qt não está disponível neste computador"
    try:
        if not m.QMediaDevices.audioInputs():
            return False, "nenhum microfone encontrado"
    except Exception:  # noqa: BLE001 - recurso do sistema
        return False, "não foi possível listar os microfones"
    if choose_format(m) is None:
        return False, "nenhum formato de áudio disponível para gravar"
    return True, ""


class VoiceRecorder(QObject):
    started = pyqtSignal()
    elapsed = pyqtSignal(int)
    finished = pyqtSignal(str)   # caminho do áudio
    failed = pyqtSignal(str)

    def __init__(self, max_seconds: int = dictation.MAX_SECONDS, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.max_seconds = max_seconds
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._poll)
        self._reset()

    def _reset(self) -> None:
        self._input = self._session = self._recorder = None
        self._path: Path | None = None
        self._began = 0.0
        self._stop_requested_at = 0.0

    @property
    def recording(self) -> bool:
        return self._recorder is not None

    def start(self) -> bool:
        if self.recording:
            return True
        ok, why = availability()
        if not ok:
            self.failed.emit(f"Não dá para gravar a voz: {why}.")
            return False
        m = _multimedia()
        file_format, codec, ext = choose_format(m)
        fd, name = tempfile.mkstemp(prefix="supaux_ditado_", suffix=ext)
        os.close(fd)
        path = Path(name)
        fmt = m.QMediaFormat(file_format)
        fmt.setAudioCodec(codec)
        session = m.QMediaCaptureSession()
        audio_input = m.QAudioInput(m.QMediaDevices.defaultAudioInput())
        session.setAudioInput(audio_input)
        recorder = m.QMediaRecorder()
        session.setRecorder(recorder)
        recorder.setMediaFormat(fmt)
        recorder.setQuality(m.QMediaRecorder.Quality.NormalQuality)
        recorder.setOutputLocation(QUrl.fromLocalFile(str(path)))
        self._input, self._session, self._recorder, self._path = audio_input, session, recorder, path
        self._began = time.monotonic()
        recorder.record()
        self._timer.start()
        self.started.emit()
        return True

    def stop(self) -> None:
        if not self.recording or self._stop_requested_at:
            return
        self._stop_requested_at = time.monotonic()
        self._recorder.stop()

    def cancel(self) -> None:
        """Para e descarta o áudio (fechar o chat no meio do ditado)."""
        if not self.recording:
            return
        path = self._path
        self._abort("")
        _remove(path)

    def _poll(self) -> None:
        if not self.recording:
            self._timer.stop()
            return
        m = _multimedia()
        if self._recorder.error() != type(self._recorder.error())(0):
            path = self._path
            self._abort(f"A gravação da voz falhou: {self._recorder.errorString() or 'erro do microfone'}.")
            _remove(path)
            return
        if not self._stop_requested_at:
            seconds = int(time.monotonic() - self._began)
            self.elapsed.emit(seconds)
            if seconds >= self.max_seconds:
                self.stop()
            return
        if self._recorder.recorderState() == m.QMediaRecorder.RecorderState.StoppedState:
            location = self._recorder.actualLocation().toLocalFile() or str(self._path)
            self._timer.stop()
            self._reset()
            path = Path(location)
            if not path.exists() or path.stat().st_size == 0:
                _remove(path)
                self.failed.emit("A gravação da voz ficou vazia. Confira o microfone e tente de novo.")
                return
            self.finished.emit(str(path))
        elif time.monotonic() - self._stop_requested_at > STOP_TIMEOUT_S:
            path = self._path
            self._abort("A gravação da voz não terminou de ser salva a tempo.")
            _remove(path)

    def _abort(self, message: str) -> None:
        self._timer.stop()
        try:
            if self._recorder is not None:
                self._recorder.stop()
        finally:
            self._reset()
        if message:
            self.failed.emit(message)


def _remove(path) -> None:
    try:
        if path:
            Path(path).unlink(missing_ok=True)
    except OSError:
        pass
