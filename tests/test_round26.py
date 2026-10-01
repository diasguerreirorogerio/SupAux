"""Abrir chamado a partir do atendimento (/chamado) com webhook opcional."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import core.agent as agent_mod
from core import notes, tickets
from core.config import AppSettings


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


class TicketServer(BaseHTTPRequestHandler):
    received: list = []
    status = 201
    reply = b'{"id": 4821, "status": "novo"}'

    def log_message(self, *args):
        pass

    def do_POST(self):  # noqa: N802
        body = self.rfile.read(int(self.headers["Content-Length"]))
        TicketServer.received.append((self.path, json.loads(body), dict(self.headers)))
        self.send_response(TicketServer.status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(TicketServer.reply)


@pytest.fixture
def ticket_server():
    TicketServer.received, TicketServer.status = [], 201
    TicketServer.reply = b'{"id": 4821, "status": "novo"}'
    server = ThreadingHTTPServer(("127.0.0.1", 0), TicketServer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/api/chamados"
    server.shutdown()
    server.server_close()


def draft(url="http://x"):
    return tickets.TicketDraft('Erro 1045 "login"', "Linha 1\nLinha 2", "Padaria Silva", url)


# --------------------------------- payload ----------------------------------- #
def test_default_payload():
    body = json.loads(tickets.build_payload(draft()))
    assert body == {"titulo": 'Erro 1045 "login"', "descricao": "Linha 1\nLinha 2",
                    "cliente": "Padaria Silva", "origem": "SupAux"}


def test_template_payload_escapes_values():
    template = '{"fields": {"summary": "{titulo}", "description": "{descricao}", "x": "{cliente}"}}'
    body = json.loads(tickets.build_payload(draft(), template))
    assert body["fields"]["summary"] == 'Erro 1045 "login"'
    assert body["fields"]["description"] == "Linha 1\nLinha 2"
    with pytest.raises(ValueError, match="não é um JSON válido"):
        tickets.build_payload(draft(), "{quebrado")


def test_ticket_id_variants():
    assert tickets._ticket_id(b'{"key": "SUP-12"}') == "SUP-12"
    assert tickets._ticket_id(b'[{"numero": 77}]') == "77"
    assert tickets._ticket_id(b"OK") == "" and tickets._ticket_id(b'{"ok": true}') == ""


# ------------------------------ envio (HTTP real) ---------------------------- #
def test_send_to_local_server(ticket_server, monkeypatch):
    monkeypatch.setenv("TICKET_TOKEN", "tok-123")
    ok, message = tickets.send(draft(ticket_server))
    assert ok and message == "chamado **4821** aberto"
    path, body, headers = TicketServer.received[0]
    assert path == "/api/chamados" and body["cliente"] == "Padaria Silva"
    assert headers["Authorization"] == "Bearer tok-123"
    assert headers["Content-Type"].startswith("application/json")


def test_send_errors(ticket_server, monkeypatch):
    monkeypatch.delenv("TICKET_TOKEN", raising=False)
    TicketServer.status, TicketServer.reply = 401, b'{"erro": "token"}'
    ok, message = tickets.send(draft(ticket_server))
    assert not ok and "401" in message and "TICKET_TOKEN" in message
    assert "Authorization" not in TicketServer.received[0][2]
    ok, message = tickets.send(draft("http://127.0.0.1:9/nada"))
    assert not ok and "não foi possível acessar" in message
    ok, message = tickets.send(draft(ticket_server), template="{quebrado")
    assert not ok and "JSON válido" in message


# ------------------------------ comando /chamado ----------------------------- #
@pytest.fixture
def agent(workdir, no_openai_key):
    return agent_mod.build_agent(AppSettings(save_history=False))


def test_ticket_needs_a_conversation(agent):
    assert "Ainda não há atendimento" in agent.invoke("/chamado")


def test_ticket_without_webhook_returns_text(agent):
    notes.add_note("Padaria Silva | usa certificado A1")
    agent.invoke("a Padaria Silva não consegue emitir NF, erro 1045")
    reply = agent.invoke("/chamado")
    assert reply.startswith("📋 **Chamado pronto para copiar**")
    assert "**Título:** a Padaria Silva não consegue emitir NF, erro 1045" in reply
    assert "**Cliente:** Padaria Silva" in reply
    assert "Registrado pelo SupAux em" in reply and "/chamado" not in reply.split("**Descrição:**")[1]
    custom = agent.invoke("/chamado NF rejeitada na Padaria")
    assert "**Título:** NF rejeitada na Padaria" in custom


def test_ticket_with_webhook_confirm_and_send(workdir, no_openai_key, ticket_server):
    agent = agent_mod.build_agent(AppSettings(save_history=False, ticket_webhook_url=ticket_server))
    agent.invoke("impressora fiscal travou no caixa 2")
    seen = []
    agent.confirm_ticket = lambda d: seen.append(d) or False
    assert agent.invoke("/chamado") == "Abertura do chamado cancelada."
    assert seen[0].url == ticket_server and TicketServer.received == []
    agent.confirm_ticket = lambda d: True
    reply = agent.invoke("/chamado Impressora travada")
    assert reply == "✅ Chamado **4821** aberto: Impressora travada"
    body = TicketServer.received[0][1]
    assert body["titulo"] == "Impressora travada" and "impressora fiscal" in body["descricao"]


def test_ticket_send_failure_keeps_text(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False,
                                              ticket_webhook_url="http://127.0.0.1:9/x"))
    agent.invoke("erro ao abrir o sistema")
    agent.confirm_ticket = lambda d: True
    reply = agent.invoke("/chamado")
    assert reply.startswith("⚠ Não foi possível abrir o chamado") and "**Título:**" in reply


def test_ticket_without_gui_never_sends(workdir, no_openai_key, ticket_server):
    agent = agent_mod.build_agent(AppSettings(save_history=False, ticket_webhook_url=ticket_server))
    agent.invoke("erro x")
    assert agent.invoke("/chamado") == "Abertura do chamado cancelada."  # sem confirmação, não envia
    assert TicketServer.received == []


def test_template_file_used(workdir, no_openai_key, ticket_server):
    (workdir / "data" / "chamado_modelo.json").write_text(
        '{"fields": {"summary": "{titulo}", "reporter": "{analista}"}}', encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings(save_history=False, ticket_webhook_url=ticket_server))
    agent.invoke("erro y")
    agent.confirm_ticket = lambda d: True
    agent.invoke("/chamado Erro Y")
    assert TicketServer.received[0][1]["fields"]["summary"] == "Erro Y"


def test_find_clients(workdir):
    assert notes.find_clients("a padaria silva caiu", ["Padaria Silva", "TI", "Silvana"]) == [
        "Padaria Silva"]
    notes.add_note("Mercado São João | x")
    assert notes.client_names() == ["Mercado São João"]


# ---------------------------------- interface -------------------------------- #
def test_worker_wires_ticket_confirmation(app):
    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    class TicketAgent(EchoAgent):
        confirm_ticket = None

    agent = TicketAgent()
    window = ChatWindow(agent)
    try:
        assert agent.confirm_ticket is not None
    finally:
        window.shutdown()
        window.deleteLater()


def test_ticket_confirmation_dialog(app, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox

    from gui.chat_window import ChatWindow, ConfirmationRequest
    from tests.test_gui import EchoAgent

    window = ChatWindow(EchoAgent())
    try:
        texts = []

        def fake_exec(box):
            texts.append((box.windowTitle(), box.text(), box.detailedText()))
            return 0

        monkeypatch.setattr(QMessageBox, "exec", fake_exec)
        request = ConfirmationRequest(draft("https://chamados.empresa/api"))
        window._confirm_email(request)
        assert request.wait() is False  # nada clicado = não abre
        title, text, details = texts[0]
        assert title == "Confirmar abertura de chamado"
        assert "Padaria Silva" in text and "chamados.empresa" in text and "Linha 2" in details
    finally:
        window.shutdown()
        window.deleteLater()


def test_settings_ticket_url(app):
    from gui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(AppSettings(ticket_webhook_url="https://x/api"))
    assert dialog.ticket_url.text() == "https://x/api"
    dialog.ticket_url.setText(" https://y/api ")
    assert dialog.result_settings().ticket_webhook_url == "https://y/api"
    dialog.deleteLater()
