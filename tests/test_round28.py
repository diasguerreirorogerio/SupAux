"""Tema automático, histórico do campo entre execuções e copiar tabela para o Excel."""
import json

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from core.config import AppSettings
from gui import theme


@pytest.fixture
def app():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


# ------------------------------ tema automático ------------------------------ #
def test_resolve_theme(app, monkeypatch):
    assert theme.resolve_theme("claro") == "claro" and theme.resolve_theme("escuro") == "escuro"
    assert theme.resolve_theme("inexistente") == "escuro"
    hints = app.styleHints()
    monkeypatch.setattr(type(hints), "colorScheme", lambda self: Qt.ColorScheme.Light)
    assert theme.resolve_theme(theme.AUTO) == "claro"
    monkeypatch.setattr(type(hints), "colorScheme", lambda self: Qt.ColorScheme.Dark)
    assert theme.resolve_theme(theme.AUTO) == "escuro"
    monkeypatch.setattr(type(hints), "colorScheme", lambda self: Qt.ColorScheme.Unknown)
    assert theme.resolve_theme(theme.AUTO) == "escuro"


def test_apply_auto_theme_uses_os_palette(app, monkeypatch):
    monkeypatch.setattr(type(app.styleHints()), "colorScheme", lambda self: Qt.ColorScheme.Light)
    theme.apply_theme(app, theme.AUTO, 10)
    assert theme.LIGHT["BG"] in app.styleSheet() or theme.LIGHT["TEXT"] in app.styleSheet()
    theme.apply_theme(app, "escuro", 10)


def test_settings_offer_auto_theme(app):
    from gui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(AppSettings(theme=theme.AUTO))
    assert dialog.theme_combo.currentData() == theme.AUTO
    assert dialog.result_settings().theme == theme.AUTO
    dialog.deleteLater()


def test_tray_follows_os_change_only_in_auto(app, monkeypatch):
    from gui import tray_app

    applied = []
    monkeypatch.setattr(tray_app.theme, "apply_theme", lambda a, n, f: applied.append(n))
    stub = type("Stub", (), {})()
    stub.app, stub.settings = app, AppSettings(theme="escuro")
    tray_app.TrayApp._on_color_scheme_changed(stub)
    assert applied == []
    stub.settings = AppSettings(theme=theme.AUTO, font_size=12)
    tray_app.TrayApp._on_color_scheme_changed(stub, Qt.ColorScheme.Light)
    assert applied == [theme.AUTO]


# ----------------------------- histórico do campo ---------------------------- #
@pytest.fixture
def chat(app):
    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    window = ChatWindow(EchoAgent())
    window._request.disconnect()
    window._request.connect(lambda text, images: None)
    yield window
    window.shutdown()
    window.deleteLater()


def test_input_history_persists(chat, tmp_path, app):
    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    path = tmp_path / "data" / "historico_campo.json"
    chat.input.set_history_file(path)
    for text in ("primeira", "/rodar bloqueios", "primeira", "terceira"):
        chat.input.remember(text)
    assert json.loads(path.read_text(encoding="utf-8")) == [
        "primeira", "/rodar bloqueios", "primeira", "terceira"]

    other = ChatWindow(EchoAgent())  # "reabrindo" o SupAux
    try:
        other.input.remember("nova desta sessão")
        other.input.set_history_file(path)
        assert other.input._history[-1] == "nova desta sessão"
        assert other.input._history[0] == "/rodar bloqueios"
        assert len(other.input._history) == 4
    finally:
        other.shutdown()
        other.deleteLater()


def test_input_history_limit_and_bad_file(chat, tmp_path):
    path = tmp_path / "h.json"
    path.write_text("{quebrado", encoding="utf-8")
    chat.input.set_history_file(path)  # arquivo ruim: ignora sem quebrar
    for i in range(60):
        chat.input.remember(f"msg {i}")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert len(saved) == chat.input.HISTORY_LIMIT and saved[-1] == "msg 59"


def test_input_history_off_does_not_write(chat, tmp_path):
    chat.input.set_history_file(None)
    chat.input.remember("não salvar")
    assert not list(tmp_path.iterdir())


def test_tray_input_history_respects_setting(app, workdir):
    from gui import tray_app

    calls = []
    stub = type("Stub", (), {})()
    stub.chat = type("C", (), {})()
    stub.chat.input = type("I", (), {"set_history_file": lambda self, p: calls.append(p)})()
    stub.settings = AppSettings(save_history=True)
    tray_app.TrayApp._apply_input_history(stub)
    assert calls[-1] == tray_app.INPUT_HISTORY_FILE
    tray_app.INPUT_HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    tray_app.INPUT_HISTORY_FILE.write_text('["x"]', encoding="utf-8")
    stub.settings = AppSettings(save_history=False)
    tray_app.TrayApp._apply_input_history(stub)
    assert calls[-1] is None and not tray_app.INPUT_HISTORY_FILE.exists()


# ------------------------------ copiar tabela --------------------------------- #
def test_tables_as_tsv():
    from gui.chat_window import tables_as_tsv

    text = ("Resultado:\n\n| login | email | obs |\n|---|---|---|\n"
            "| maria | m@x.com | a \\| b |\n| `joao` | NULL | |\n\n*2 linha(s).*\n\n"
            "| a | b |\n|:--|--:|\n| 1 | 2 |")
    assert tables_as_tsv(text) == ("login\temail\tobs\nmaria\tm@x.com\ta | b\njoao\tNULL\t"
                                   "\n\na\tb\n1\t2")
    assert tables_as_tsv("sem tabela | aqui") == ""


def test_copy_table_menu(chat, monkeypatch):
    from PyQt6.QtWidgets import QMenu

    bubble = chat.add_message("| a | b |\n|---|---|\n| 1 | 2 |", "bot")
    shown = {}
    monkeypatch.setattr(QMenu, "exec",
                        lambda menu, *a: shown.update({x.text(): x for x in menu.actions()}))
    bubble._show_context_menu(bubble.label.rect().center())
    shown["Copiar tabela (para o Excel)"].trigger()
    assert QApplication.clipboard().text() == "a\tb\n1\t2"
    plain = chat.add_message("sem tabela", "bot")
    shown.clear()
    plain._show_context_menu(plain.label.rect().center())
    assert "Copiar tabela (para o Excel)" not in shown
