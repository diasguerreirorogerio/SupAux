import os
import sys

import pytest

from core import autostart


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")
def test_linux_autostart_desktop_file(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert not autostart.is_enabled()
    assert autostart.set_enabled(True) and autostart.is_enabled()
    content = (tmp_path / "autostart" / "supaux.desktop").read_text(encoding="utf-8")
    assert "main.py" in content and "Terminal=false" in content
    assert autostart.set_enabled(False) and not autostart.is_enabled()


# Mexe no registro real do usuário: só roda no runner descartável do CI
@pytest.mark.skipif(sys.platform != "win32" or not os.environ.get("CI"),
                    reason="Windows no CI")
def test_windows_autostart_registry():
    try:
        assert autostart.set_enabled(True) and autostart.is_enabled()
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, autostart._RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, autostart.APP_ID)
        assert "pythonw" in value.lower() and "main.py" in value
    finally:
        assert autostart.set_enabled(False) and not autostart.is_enabled()
