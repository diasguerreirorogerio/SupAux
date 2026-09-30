"""Atalho global de teclado (funciona mesmo com a janela oculta).

Usa `pynput`, que roda o listener numa thread própria. O callback apenas emite
um sinal Qt, que é entregue na thread da GUI via conexão enfileirada.
Se o pynput não estiver disponível (ex.: Wayland, servidor sem display), o app
segue funcionando normalmente, só sem o atalho.
"""
from __future__ import annotations

import logging

from PyQt6.QtCore import QObject, pyqtSignal

log = logging.getLogger(__name__)


class GlobalHotkey(QObject):
    activated = pyqtSignal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._listener = None
        self.combination: str | None = None

    def register(self, combination: str) -> bool:
        """Registra (ou substitui) o atalho. Formato pynput: '<ctrl>+<shift>+<space>'."""
        self.unregister()
        try:
            from pynput import keyboard

            self._listener = keyboard.GlobalHotKeys({combination: self.activated.emit})
            self._listener.daemon = True
            self._listener.start()
        except Exception as exc:  # noqa: BLE001 - atalho é opcional
            log.warning("Atalho global indisponível (%s): %s", combination, exc)
            self._listener = None
            self.combination = None
            return False
        self.combination = combination
        log.info("Atalho global registrado: %s", combination)
        return True

    def unregister(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
            self.combination = None


def pretty_hotkey(combination: str) -> str:
    """'<ctrl>+<shift>+<space>' -> 'Ctrl+Shift+Space'."""
    return "+".join(p.strip("<>").capitalize() for p in combination.split("+"))
