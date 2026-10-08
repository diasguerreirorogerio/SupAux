"""Rodada 64: aviso de versão nova no GitHub para quem instalou pelo código-fonte."""
import http.server
import threading
from pathlib import Path

import pytest

from core import updater

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def github(tmp_path):
    state = {"body": b'APP_NAME = "SupAux"\nAPP_VERSION = "0.70.0"\n', "hits": 0}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            state["hits"] += 1
            self.send_response(200)
            self.end_headers()
            self.wfile.write(state["body"])

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{httpd.server_address[1]}/core/config.py"
    yield state
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def install(tmp_path):
    app = tmp_path / "SupAux"
    app.mkdir()
    (app / "atualizar.bat").write_text("x")
    return app


def test_notice_once_a_day(github, install, tmp_path):
    folder = tmp_path / "upd"
    text = updater.source_notice("0.62.0", install, False, url=github["url"], folder=folder, today="2026-10-08")
    assert "**0.70.0** (você usa a 0.62.0)" in text and "atualizar.bat" in text
    assert updater.source_notice("0.62.0", install, False, url=github["url"], folder=folder, today="2026-10-08") == ""
    assert github["hits"] == 1  # no mesmo dia nem consulta de novo
    assert updater.source_notice("0.62.0", install, False, url=github["url"], folder=folder, today="2026-10-09")


def test_no_notice_when_current_or_not_applicable(github, install, tmp_path):
    kw = {"url": github["url"], "today": "2026-10-08"}
    assert updater.source_notice("0.70.0", install, False, folder=tmp_path / "a", **kw) == ""  # em dia
    assert updater.source_notice("0.62.0", install, True, folder=tmp_path / "b", **kw) == ""   # .exe
    assert updater.source_notice("0.62.0", install, False, enabled=False, folder=tmp_path / "c", **kw) == ""
    assert updater.source_notice("0.62.0", tmp_path, False, folder=tmp_path / "d", **kw) == ""  # sem atualizar.bat
    (install / ".git").mkdir()
    assert updater.source_notice("0.62.0", install, False, folder=tmp_path / "e", **kw) == ""   # clone git
    assert github["hits"] == 1  # só o primeiro caso chegou a consultar


def test_offline_or_garbage_is_silent_and_retries(github, install, tmp_path):
    folder = tmp_path / "upd"
    assert updater.source_notice("0.62.0", install, False, url="http://127.0.0.1:9/x", folder=folder,
                                 today="2026-10-08") == ""
    assert not (folder / updater.SOURCE_CHECKED_FILE).exists()  # sem rede: tenta na próxima abertura
    github["body"] = b"<html>pagina de erro</html>"
    assert updater.latest_source_version(github["url"]) == ""


def test_agent_wiring_setting_and_docs():
    from core.config import AppSettings

    assert AppSettings().check_source_updates is True
    agent = (ROOT / "core" / "agent.py").read_text(encoding="utf-8")
    assert "updater.source_notice(APP_VERSION" in agent and "self.settings.check_source_updates" in agent
    dialog = (ROOT / "gui" / "settings_dialog.py").read_text(encoding="utf-8")
    assert "check_source_updates=self.check_source_updates.isChecked()" in dialog
    assert updater.SOURCE_VERSION_URL.startswith("https://raw.githubusercontent.com/diasguerreirorogerio/SupAux/main/")
    for doc in ("README.md", "CHANGELOG.md"):
        assert "versão nova no GitHub" in (ROOT / doc).read_text(encoding="utf-8"), doc
