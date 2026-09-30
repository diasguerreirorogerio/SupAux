"""Executa funções bloqueantes (rede, banco) fora da thread da GUI."""
from __future__ import annotations

from typing import Any, Callable

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal


class _Signals(QObject):
    finished = pyqtSignal(object)


class _Task(QRunnable):
    def __init__(self, fn: Callable[[], Any], signals: _Signals) -> None:
        super().__init__()
        self.fn = fn
        self.signals = signals

    def run(self) -> None:
        try:
            result = self.fn()
        except Exception as exc:  # noqa: BLE001 - o chamador recebe a exceção como resultado
            result = exc
        try:
            self.signals.finished.emit(result)
        except RuntimeError:  # dono (e seus sinais) já destruído: ninguém espera o resultado
            pass


def run_in_background(fn: Callable[[], Any], on_done: Callable[[Any], None],
                      owner: QObject) -> None:
    """Roda `fn` num pool de threads e chama `on_done(resultado)` na thread da GUI.

    Os sinais pertencem a `owner`: se ele for destruído antes do término
    (ex.: diálogo fechado), o callback simplesmente não é chamado.
    """
    signals = _Signals(owner)  # criado na thread da GUI -> entrega enfileirada nela
    signals.finished.connect(on_done)
    signals.finished.connect(signals.deleteLater)
    QThreadPool.globalInstance().start(_Task(fn, signals))
