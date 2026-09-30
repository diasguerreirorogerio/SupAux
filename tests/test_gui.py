import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QCoreApplication  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402


class EchoAgent:
    def __init__(self):
        import threading

        self.confirm_email = None
        self.on_progress = None
        self.on_token = None
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def invoke(self, message):
        import time

        self._cancel.clear()
        if message == "/erro":
            raise RuntimeError("falha simulada")
        if message.startswith("stream:"):
            words = message.removeprefix("stream:").split()
            for i in range(1, len(words) + 1):
                if self._cancel.is_set():
                    return " ".join(words[:i - 1]) + " (interrompida)"
                self.on_token(" ".join(words[:i]))
                time.sleep(0.08)  # acima do limite de taxa do worker
            return " ".join(words) + "."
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


def test_streaming_grows_a_single_bubble(app, chat):
    before = len(chat._bubbles)
    seen = []
    chat.input.setPlainText("stream:uma resposta longa em partes")
    chat.send_message()
    # durante o streaming, a bolha do bot já existe e vai crescendo
    assert wait_until(app, lambda: len(chat._bubbles) == before + 2 and chat._busy)
    seen.append(chat._bubbles[-1].raw_text)
    assert wait_until(app, lambda: not chat._busy)
    assert len(chat._bubbles) == before + 2  # user + UMA bolha do bot
    assert chat._bubbles[-1].raw_text == "uma resposta longa em partes."
    assert seen[0] != chat._bubbles[-1].raw_text  # houve texto parcial antes do final


def test_send_button_becomes_stop_and_interrupts(app, chat):
    chat.input.setPlainText("stream:" + " ".join(f"palavra{i}" for i in range(40)))
    chat.send_message()
    assert wait_until(app, lambda: chat._streaming_bubble is not None)
    assert chat.send_btn.text() == "■" and chat.send_btn.isEnabled()
    chat.send_btn.click()
    assert not chat.send_btn.isEnabled()  # evita cliques repetidos enquanto interrompe
    assert wait_until(app, lambda: not chat._busy)
    assert chat._bubbles[-1].raw_text.endswith("(interrompida)")
    assert chat.send_btn.text() == "➤"


def test_input_history_with_arrow_keys(app, chat):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    for text in ("primeira", "segunda"):
        chat.input.setPlainText(text)
        chat.send_message()
        assert wait_until(app, lambda: not chat._busy)
    chat.input.setPlainText("rascunho")
    QTest.keyClick(chat.input, Qt.Key.Key_Up)
    assert chat.input.toPlainText() == "segunda"
    QTest.keyClick(chat.input, Qt.Key.Key_Up)
    assert chat.input.toPlainText() == "primeira"
    QTest.keyClick(chat.input, Qt.Key.Key_Up)  # já no começo: fica
    assert chat.input.toPlainText() == "primeira"
    QTest.keyClick(chat.input, Qt.Key.Key_Down)
    QTest.keyClick(chat.input, Qt.Key.Key_Down)
    assert chat.input.toPlainText() == "rascunho"  # rascunho preservado


def test_export_conversation_markdown(app, chat):
    chat.input.setPlainText("pergunta exportada")
    chat.send_message()
    assert wait_until(app, lambda: not chat._busy and chat._bubbles[-1].role == "bot")
    md = chat.conversation_markdown()
    assert md.startswith("# Conversa SupAux")
    assert "### Você" in md and "pergunta exportada" in md
    assert "### SupAux" in md and "eco: pergunta exportada" in md


def test_answers_can_be_rated_but_commands_cannot(app, chat, tmp_path, monkeypatch):
    from core import feedback

    monkeypatch.chdir(tmp_path)  # data/feedback.jsonl isolado
    chat.input.setPlainText("/status")
    chat.send_message()
    assert wait_until(app, lambda: not chat._busy)
    assert chat._bubbles[-1]._rate_buttons == []  # comando: sem avaliação

    chat.input.setPlainText("como emitir nota?")
    chat.send_message()
    assert wait_until(app, lambda: not chat._busy)
    answer = chat._bubbles[-1]
    assert [b.text() for b in answer._rate_buttons] == ["👍", "👎"]
    answer._rate_buttons[1].click()
    assert not any(b.isEnabled() for b in answer._rate_buttons)
    saved = feedback.load_feedback()
    assert saved[-1]["avaliacao"] == "negativa"
    assert saved[-1]["pergunta"] == "como emitir nota?"
    assert saved[-1]["resposta"] == "eco: como emitir nota?"


def test_notifies_when_answer_arrives_with_window_hidden(app, chat):
    notified = []
    chat.response_ready_hidden.connect(notified.append)
    chat.show_and_raise()
    chat.input.setPlainText("visível")
    chat.send_message()
    assert wait_until(app, lambda: not chat._busy)
    assert notified == []
    chat.input.setPlainText("stream:resposta longa demorada aqui")
    chat.send_message()
    chat.hide_to_tray()  # usuário escondeu a janela enquanto a IA respondia
    assert wait_until(app, lambda: not chat._busy)
    assert notified == ["resposta longa demorada aqui."]


def test_zoom_shortcuts_emit_requests(app, chat):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    chat.show_and_raise()  # atalhos valem com a janela ativa (foco no campo de texto)
    app.processEvents()
    requests = []
    chat.zoom_requested.connect(requests.append)
    for key in (Qt.Key.Key_Equal, Qt.Key.Key_Minus, Qt.Key.Key_0):
        QTest.keyClick(chat.input, key, Qt.KeyboardModifier.ControlModifier)
    assert requests == [1, -1, 0]


def test_settings_dialog_round_trip(app):
    from core.config import AppSettings
    from gui.settings_dialog import SettingsDialog

    settings = AppSettings(llm_model="gpt-4.1", pg_port=6543, email_allowed_domains="a.com")
    dialog = SettingsDialog(settings)
    assert dialog.result_settings() == _with_profiles(settings)
    dialog.deleteLater()
    QCoreApplication.processEvents()


def _with_profiles(settings):
    """O diálogo sempre grava a lista de perfis (mesmo com um só): normaliza o esperado."""
    import dataclasses

    from core.db_profiles import load_profiles, store_profiles

    expected = dataclasses.replace(settings)
    store_profiles(expected, load_profiles(settings), settings.active_db_profile)
    return expected
