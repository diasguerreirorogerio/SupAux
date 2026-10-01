"""Privacidade na tela (🙈), ações rápidas abaixo das respostas e rolagem inteligente."""
import pytest
from PyQt6.QtWidgets import QApplication

from core.config import AppSettings

TABLE = ("| login | email | cpf |\n|---|---|---|\n"
         "| maria | maria@cliente.com.br | 529.982.247-25 |\n\n*1 linha(s).*")


@pytest.fixture
def app():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


@pytest.fixture
def window(app):
    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    window = ChatWindow(EchoAgent())
    window.resize(420, 620)
    sent = []
    window._request.disconnect()
    window._request.connect(lambda text, images: sent.append(text))
    window.sent = sent
    yield window
    window.shutdown()
    window.deleteLater()


def respond(window, question, answer):
    window._last_question = question
    window._busy = True
    window._on_response(answer)
    return window._bubbles[-1]


def actions_of(bubble):
    from PyQt6.QtWidgets import QPushButton

    return {b.text(): b for b in bubble.findChildren(QPushButton, "QuickAction")}


# ------------------------------- privacidade -------------------------------- #
def test_privacy_masks_display_but_keeps_raw_text(window):
    bubble = respond(window, "quem é?", "Cliente maria@cliente.com.br, CPF 529.982.247-25")
    changes = []
    window.privacy_changed.connect(changes.append)
    window.set_privacy(True)
    shown = bubble.label.text()
    assert "529.982.247-25" not in shown and "[CPF]" in shown and "m***@cliente.com.br" in shown
    assert bubble.raw_text.endswith("529.982.247-25")  # copiar continua real
    assert window.privacy_label.isVisibleTo(window) and changes == [True]

    later = window.add_message("Telefone (11) 98765-4321", "bot")  # novas também mascaradas
    assert "98765-4321" not in later.label.text()
    later.set_text("CPF 529.982.247-25 de novo")  # streaming/atualização também
    assert "529.982.247-25" not in later.label.text()

    window.toggle_privacy()
    assert "529.982.247-25" in bubble.label.text() and changes == [True, False]
    assert not window.privacy_label.isVisibleTo(window)
    window.set_privacy(False)  # sem mudança: não emite
    assert changes == [True, False]


def test_privacy_survives_cleared_conversation(window):
    window.add_message("CPF 529.982.247-25", "bot")
    window._busy = False
    window.clear_conversation()
    window.set_privacy(True)  # bolhas apagadas não quebram
    assert window._privacy


def test_tray_privacy_action_syncs(app, monkeypatch):
    from gui import tray_app

    class FakeAction:
        def __init__(self):
            self.checked, self.blocked = False, []

        def isChecked(self):
            return self.checked

        def setChecked(self, v):
            self.checked = v

        def blockSignals(self, v):
            self.blocked.append(v)

    stub = type("Stub", (), {})()
    stub.privacy_action = FakeAction()
    tray_app.TrayApp._sync_privacy_action(stub, True)
    assert stub.privacy_action.checked and stub.privacy_action.blocked == [True, False]


# ------------------------------ ações rápidas ------------------------------- #
def test_sql_result_offers_export_and_save(window, monkeypatch):
    import gui.chat_window as cw

    bubble = respond(window, "/sql SELECT login FROM usuarios", TABLE)
    actions = actions_of(bubble)
    assert set(actions) == {"📄 Exportar", "💾 Salvar consulta", "🔍 Explicar"}
    actions["📄 Exportar"].click()
    assert window.sent == ["/exportar"]
    window._busy = False
    monkeypatch.setattr(cw.QInputDialog, "getText",
                        staticmethod(lambda *a, **k: ("Usuarios Bloqueados", True)))
    actions["💾 Salvar consulta"].click()
    assert window.sent[-1] == "/salvar-consulta usuarios_bloqueados"


def test_saved_query_result_offers_export_and_explain(window):
    bubble = respond(window, "/rodar bloqueios", TABLE)
    assert set(actions_of(bubble)) == {"📄 Exportar", "🔍 Explicar"}
    error = respond(window, "/sql SELECT x", "⚠ Erro ao executar a consulta: coluna x não existe")
    assert actions_of(error) == {}  # sem tabela, sem ações


def test_free_question_offers_rewrite(window):
    bubble = respond(window, "por que a conta bloqueou?", "Cinco senhas erradas seguidas.")
    actions = actions_of(bubble)
    assert set(actions) == {"✉ Para o cliente"}
    actions["✉ Para o cliente"].click()
    assert window.sent == ["/para-cliente Cinco senhas erradas seguidas."]
    other = respond(window, "/ajuda", "Comandos…")
    assert actions_of(other) == {}


def test_cancelled_save_query_does_nothing(window, monkeypatch):
    import gui.chat_window as cw

    monkeypatch.setattr(cw.QInputDialog, "getText", staticmethod(lambda *a, **k: ("", False)))
    window._ask_save_query()
    assert window.sent == []


# ------------------------------ rolagem ------------------------------------- #
def _fill(window, app, n=12):
    for i in range(n):
        window.add_message(f"mensagem {i} " + "texto longo " * 40, "bot")
    for _ in range(10):
        app.processEvents()


def test_follows_bottom_when_already_there(window, app):
    window.show()
    _fill(window, app)
    bar = window.scroll.verticalScrollBar()
    assert bar.maximum() > 0 and bar.value() == bar.maximum()
    assert not window.new_messages_btn.isVisible()


def test_new_messages_button_when_reading_above(window, app):
    window.show()
    _fill(window, app)
    bar = window.scroll.verticalScrollBar()
    bar.setValue(0)
    app.processEvents()
    window.add_message("resposta nova " + "x " * 200, "bot")
    for _ in range(10):
        app.processEvents()
    assert bar.value() == 0  # não pulou de posição
    assert window.new_messages_btn.isVisible()
    window.new_messages_btn.click()
    for _ in range(5):
        app.processEvents()
    assert bar.value() == bar.maximum() and not window.new_messages_btn.isVisible()


def test_sending_scrolls_to_bottom(window, app):
    window.show()
    _fill(window, app)
    bar = window.scroll.verticalScrollBar()
    bar.setValue(0)
    app.processEvents()
    window.input.setPlainText("nova pergunta")
    window.send_message()
    for _ in range(10):
        app.processEvents()
    assert bar.value() == bar.maximum()
    assert window.sent == ["nova pergunta"]


def test_settings_untouched():
    assert not hasattr(AppSettings(), "screen_privacy")  # vale só na sessão
