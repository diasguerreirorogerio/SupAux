import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QCoreApplication  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402


class EchoAgent:
    def __init__(self):
        self.confirm_email = None
        self.on_progress = None

    def invoke(self, message):
        if message == "/erro":
            raise RuntimeError("falha simulada")
        return f"eco: {message}"

    def reset(self):
        pass

    def status(self):
        return "Online · teste", True

    def warmup(self):
        return None


@pytest.fixture(scope="module")
def app():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


def wait_until(app, predicate, timeout_ms=3000):
    import time

    end = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def chat(app):
    from gui.chat_window import ChatWindow

    window = ChatWindow(EchoAgent())
    yield window
    window.shutdown()
    window.deleteLater()


def test_close_button_hides_instead_of_quitting(app, chat):
    hidden = []
    chat.hidden_to_tray.connect(lambda: hidden.append(True))
    chat.show_and_raise()
    assert chat.isVisible()
    chat.close()
    assert not chat.isVisible() and hidden == [True]
    chat.show_and_raise()
    assert chat.isVisible()


def test_message_round_trip_and_errors(app, chat):
    chat.input.setPlainText("olá")
    chat.send_message()
    assert wait_until(app, lambda: chat._bubbles[-1].role == "bot" and not chat._busy)
    assert chat._bubbles[-1].raw_text == "eco: olá"

    chat.input.setPlainText("/erro")
    chat.send_message()
    assert wait_until(app, lambda: chat._bubbles[-1].role == "error")
    assert "Online · teste" in chat.status_label.text()


def test_copy_message_to_clipboard(app, chat):
    chat._bubbles[0].copy_to_clipboard()
    assert QApplication.clipboard().text() == chat._bubbles[0].raw_text


def test_settings_dialog_round_trip(app):
    from core.config import AppSettings
    from gui.settings_dialog import SettingsDialog

    settings = AppSettings(llm_model="gpt-4.1", pg_port=6543, email_allowed_domains="a.com")
    dialog = SettingsDialog(settings)
    assert dialog.result_settings() == settings
    dialog.deleteLater()
    QCoreApplication.processEvents()
