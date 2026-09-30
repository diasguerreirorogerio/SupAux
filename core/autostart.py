"""Iniciar o SupAux junto com o sistema operacional (por usuário, sem admin).

- Windows: valor em HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run
- Linux: arquivo ~/.config/autostart/supaux.desktop (padrão freedesktop)
O estado é sempre lido do sistema (não do QSettings), para refletir a verdade
mesmo se o usuário remover a entrada manualmente.
"""
from __future__ import annotations

import logging
import os
import shlex
import subprocess
import sys
from pathlib import Path

log = logging.getLogger(__name__)

APP_ID = "SupAux"
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_MAIN = Path(__file__).resolve().parent.parent / "main.py"


def is_supported() -> bool:
    return sys.platform == "win32" or sys.platform.startswith("linux")


def launch_command() -> list[str]:
    """Comando que inicia o app em segundo plano, sem console."""
    if getattr(sys, "frozen", False):  # executável do PyInstaller
        return [sys.executable]
    exe = Path(sys.executable)
    if sys.platform == "win32":
        pythonw = exe.with_name("pythonw.exe")
        exe = pythonw if pythonw.exists() else exe
    return [str(exe), str(_MAIN)]


def is_enabled() -> bool:
    try:
        if sys.platform == "win32":
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
                winreg.QueryValueEx(key, APP_ID)
            return True
        if sys.platform.startswith("linux"):
            return _desktop_file().exists()
    except OSError:
        return False
    return False


def set_enabled(enabled: bool) -> bool:
    """Ativa/desativa. Retorna True se o estado final é o desejado."""
    try:
        if sys.platform == "win32":
            import winreg

            if enabled:
                # CreateKeyEx abre ou cria: a chave Run pode não existir num perfil novo
                with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0,
                                        winreg.KEY_SET_VALUE) as key:
                    winreg.SetValueEx(key, APP_ID, 0, winreg.REG_SZ,
                                      subprocess.list2cmdline(launch_command()))
            else:
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0,
                                        winreg.KEY_SET_VALUE) as key:
                        winreg.DeleteValue(key, APP_ID)
                except FileNotFoundError:
                    pass  # chave ou valor inexistente: já está desativado
        elif sys.platform.startswith("linux"):
            path = _desktop_file()
            if enabled:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(
                    "[Desktop Entry]\nType=Application\nName=SupAux\n"
                    "Comment=Agente de suporte técnico\n"
                    f"Exec={shlex.join(launch_command())}\n"
                    "X-GNOME-Autostart-enabled=true\nTerminal=false\n",
                    encoding="utf-8",
                )
            else:
                path.unlink(missing_ok=True)
        else:
            return False
    except OSError as exc:
        log.warning("Não foi possível alterar o início automático: %s", exc)
        return False
    log.info("Início automático %s", "ativado" if enabled else "desativado")
    return is_enabled() == enabled


def _desktop_file() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "autostart" / "supaux.desktop"
