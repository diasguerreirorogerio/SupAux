"""Importar páginas web para a base, copiar código e enviar resposta por e-mail."""
import io
import json
import urllib.error

import pytest

import core.agent as agent_mod
from core.config import AppSettings
from rag import web_import


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


class FakeResponse(io.BytesIO):
    def __init__(self, body: bytes, ctype="text/html; charset=utf-8"):
        super().__init__(body)
        from email.message import Message

        self.headers = Message()
        self.headers["Content-Type"] = ctype


def opener_for(pages: dict):
    def opener(request, timeout=None):
        url = request.full_url
        assert request.get_header("User-agent").startswith("SupAux")
        page = pages[url]
        if isinstance(page, Exception):
            raise page
        return FakeResponse(*page) if isinstance(page, tuple) else FakeResponse(page)
    return opener


PAGE = ("<html><head><script>x()</script></head><body><h1>Erro E-900</h1>"
        "<p>O certificado A1 venceu: importe o novo arquivo .pfx.</p></body></html>").encode()


# ------------------------------- importação --------------------------------- #
def test_import_url_saves_page_and_registry(tmp_path):
    kb, registry = tmp_path / "kb", tmp_path / "fontes.json"
    url = "https://wiki.empresa/suporte/erro-e900?v=2"
    path = web_import.import_url(url, kb, registry, opener_for({url: PAGE}))
    assert path.parent == kb / "web" and path.suffix == ".html"
    assert path.name.startswith("wiki_empresa_suporte_erro_e900")
    text = path.read_text(encoding="utf-8")
    assert text.startswith(f"<!-- fonte: {url} |") and "Erro E-900" in text
    assert url in json.loads(registry.read_text(encoding="utf-8"))
    assert web_import.sources_list(registry)[0][0] == url


def test_import_plain_text_and_latin1(tmp_path):
    url = "http://intranet/leia-me.txt"
    page = ("Instruções de instalação".encode("latin-1"), "text/plain; charset=iso-8859-1")
    path = web_import.import_url(url, tmp_path, tmp_path / "f.json", opener_for({url: page}))
    assert path.suffix == ".txt" and "Instruções" in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("url, page, message", [
    ("ftp://x/arquivo", None, "http:// ou https://"),
    ("wiki/pagina", None, "http:// ou https://"),
    ("https://x/manual.pdf", (b"%PDF", "application/pdf"), "não é uma página de texto"),
    ("https://x/vazia", b"   ", "veio vazia"),
    ("https://x/privada", urllib.error.HTTPError("https://x/privada", 403, "Forbidden", {}, None),
     "403 Forbidden (a página exige login?"),
    ("https://fora-do-ar", urllib.error.URLError("Name or service not known"),
     "não foi possível acessar"),
])
def test_import_errors(tmp_path, url, page, message):
    with pytest.raises(web_import.ImportFailed, match=message.replace("(", r"\(").replace("?", r"\?")):
        web_import.import_url(url, tmp_path, tmp_path / "f.json", opener_for({url: page}))
    assert not (tmp_path / "f.json").exists()


def test_page_too_big(tmp_path, monkeypatch):
    monkeypatch.setattr(web_import, "MAX_BYTES", 10)
    with pytest.raises(web_import.ImportFailed, match="grande demais"):
        web_import.import_url("https://x/a", tmp_path, tmp_path / "f.json",
                              opener_for({"https://x/a": b"<p>" + b"x" * 50 + b"</p>"}))


def test_refresh_all(tmp_path):
    registry = tmp_path / "f.json"
    ok, bad = "https://wiki/a", "https://wiki/b"
    web_import.import_url(ok, tmp_path, registry, opener_for({ok: PAGE}))
    web_import.import_url(bad, tmp_path, registry, opener_for({bad: PAGE}))
    pages = {ok: b"<p>versao nova da pagina</p>", bad: urllib.error.URLError("timeout")}
    done, failed = web_import.refresh_all(tmp_path, registry, opener_for(pages))
    assert done == [ok] and len(failed) == 1 and failed[0].startswith(bad)
    assert "versao nova" in (tmp_path / "web" / web_import._file_name(ok, ".html")).read_text(
        encoding="utf-8")


def test_import_commands(workdir, no_openai_key, monkeypatch):
    url = "https://wiki.empresa/e900"
    monkeypatch.setattr(web_import.urllib.request, "urlopen", opener_for({url: PAGE}))
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "Nenhuma página importada" in agent.invoke("/atualizar-web")
    reply = agent.invoke(f"/importar-url {url}")
    assert "Página importada para a base como `web/wiki_empresa_e900.html`" in reply
    found = agent.invoke("/buscar certificado pfx E-900")
    assert "web/wiki_empresa_e900.html" in found
    assert url in agent.invoke("/importar-url")  # lista as importadas
    assert "1 página(s) atualizada(s)" in agent.invoke("/atualizar-web")
    assert "http:// ou https://" in agent.invoke("/importar-url wiki/pagina")


# ------------------------------- copiar código ------------------------------ #
def test_code_blocks():
    from gui.chat_window import code_blocks

    text = ("Rode:\n\n```sql\nSELECT pid\nFROM pg_stat_activity;\n```\n\ne depois\n\n"
            "~~~\nsystemctl restart app\n~~~\n\n```\n\n```")
    assert code_blocks(text) == ["SELECT pid\nFROM pg_stat_activity;", "systemctl restart app"]
    assert code_blocks("sem código") == []


def test_bubble_menu_offers_copy_code_and_email(app, monkeypatch):
    from PyQt6.QtWidgets import QApplication, QMenu

    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    window = ChatWindow(EchoAgent())
    try:
        bubble = window.add_message("Use:\n\n```sql\nSELECT 1;\n```", "bot")
        shown = {}

        def fake_exec(menu, *args):
            shown["actions"] = {a.text(): a for a in menu.actions() if a.text()}

        monkeypatch.setattr(QMenu, "exec", fake_exec)
        bubble._show_context_menu(bubble.label.rect().center())
        actions = shown["actions"]
        assert "Copiar código" in actions and "Enviar por e-mail…" in actions
        actions["Copiar código"].trigger()
        assert QApplication.clipboard().text() == "SELECT 1;"
        emails = []
        window.email_answer_requested.connect(emails.append)
        actions["Enviar por e-mail…"].trigger()
        assert emails == ["Use:\n\n```sql\nSELECT 1;\n```"]

        user = window.add_message("minha pergunta", "user")
        user._show_context_menu(user.label.rect().center())
        assert "Enviar por e-mail…" not in shown["actions"]
        assert "Copiar código" not in shown["actions"]
    finally:
        window.shutdown()
        window.deleteLater()


# ---------------------------- enviar por e-mail ----------------------------- #
def test_tray_email_answer(app, monkeypatch):
    from gui import tray_app

    commands = []
    answers = iter([("ana@empresa.com", True), ("Suporte | conta", True)])
    monkeypatch.setattr(tray_app.QInputDialog, "getText",
                        staticmethod(lambda *a, **k: next(answers)))
    stub = type("Stub", (), {})()
    stub.settings = AppSettings(email_default_to="suporte@empresa.com")
    stub.chat = type("C", (), {"run_command": lambda self, c, d: commands.append((c, d))})()
    tray_app.TrayApp.email_answer(stub, "### Conta liberada\n\nPode entrar.")
    command, display = commands[0]
    assert command == "/email ana@empresa.com | Suporte - conta | ### Conta liberada\n\nPode entrar."
    assert display == "✉ Enviar a resposta por e-mail para ana@empresa.com"


def test_tray_email_answer_default_subject_and_cancel(app, monkeypatch):
    from gui import tray_app

    seen = []

    def fake_get_text(parent, title, label, text=""):
        seen.append(text)
        return (text, True) if len(seen) == 2 else ("x@y.com", True)

    monkeypatch.setattr(tray_app.QInputDialog, "getText", staticmethod(fake_get_text))
    stub = type("Stub", (), {})()
    stub.settings = AppSettings(email_default_to="suporte@empresa.com")
    commands = []
    stub.chat = type("C", (), {"run_command": lambda self, c, d: commands.append(c)})()
    tray_app.TrayApp.email_answer(stub, "**Reinicie o spooler** da impressora.")
    assert seen == ["suporte@empresa.com", "Suporte técnico - Reinicie o spooler** da impressora."]
    monkeypatch.setattr(tray_app.QInputDialog, "getText",
                        staticmethod(lambda *a, **k: ("", False)))
    tray_app.TrayApp.email_answer(stub, "texto")
    assert len(commands) == 1


def test_email_command_goes_through_confirmation(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False, smtp_host="smtp.x",
                                              smtp_from="sup@empresa.com"))
    asked = []
    agent.confirm_email = lambda draft: asked.append(draft) or False  # usuário cancela
    reply = agent.invoke("/email ana@empresa.com | Assunto | linha 1\n\n```sql\nSELECT 1\n```")
    assert asked and asked[0].body.endswith("SELECT 1\n```") and "cancel" in reply.lower()
