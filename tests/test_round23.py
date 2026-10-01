"""IA em servidor compatível com a OpenAI (Ollama, LM Studio, Azure, gateway)."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import core.agent as agent_mod
from core import diagnostics, llm_config
from core.config import AppSettings


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


def compat(url="http://localhost:11434/v1", **kw):
    return AppSettings(save_history=False, llm_provider="compativel", llm_base_url=url,
                       llm_model="llama3.1", embedding_model="nomic-embed-text", **kw)


# --------------------------- servidor de mentira ---------------------------- #
class FakeOpenAIServer(BaseHTTPRequestHandler):
    """Fala o protocolo da OpenAI (o que Ollama e LM Studio expõem em /v1)."""
    requests: list = []

    def log_message(self, *args):  # silencioso nos testes
        pass

    def _json(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        FakeOpenAIServer.requests.append(("GET", self.path, None, self.headers.get("Authorization")))
        if self.path.endswith("/models"):
            self._json({"object": "list", "data": [
                {"id": "qwen2.5", "object": "model", "created": 0, "owned_by": "local"},
                {"id": "llama3.1", "object": "model", "created": 0, "owned_by": "local"}]})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOpenAIServer.requests.append(("POST", self.path, body, self.headers.get("Authorization")))
        if self.path.endswith("/embeddings"):
            inputs = body["input"] if isinstance(body["input"], list) else [body["input"]]
            self._json({"object": "list", "model": body["model"], "data": [
                {"object": "embedding", "index": i, "embedding": [0.1, 0.2, 0.3]}
                for i, _ in enumerate(inputs)], "usage": {"prompt_tokens": 1, "total_tokens": 1}})
            return
        answer = "Resposta do servidor local."
        if not body.get("stream"):
            self._json({"id": "x", "object": "chat.completion", "created": 0, "model": body["model"],
                        "choices": [{"index": 0, "finish_reason": "stop",
                                     "message": {"role": "assistant", "content": answer}}],
                        "usage": {"prompt_tokens": 5, "completion_tokens": 4, "total_tokens": 9}})
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        chunks = [{"role": "assistant", "content": ""}, {"content": "Resposta do "},
                  {"content": "servidor local."}]
        for i, delta in enumerate(chunks):
            event = {"id": "x", "object": "chat.completion.chunk", "created": 0,
                     "model": body["model"],
                     "choices": [{"index": 0, "delta": delta,
                                  "finish_reason": "stop" if i == len(chunks) - 1 else None}]}
            self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
        usage = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": body["model"],
                 "choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 4,
                                          "total_tokens": 9}}
        self.wfile.write(f"data: {json.dumps(usage)}\n\ndata: [DONE]\n\n".encode())


@pytest.fixture
def local_server():
    FakeOpenAIServer.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOpenAIServer)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/v1"
    server.shutdown()
    server.server_close()


# ------------------------------- configuração ------------------------------- #
def test_llm_config_openai(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    s = AppSettings()
    assert not llm_config.ai_configured(s) and llm_config.client_kwargs(s) == {}
    assert llm_config.missing_reason(s) == "sem chave OpenAI (.env)"
    monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
    assert llm_config.ai_configured(s) and llm_config.server_label(s) == "OpenAI"


def test_llm_config_compatible(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    s = compat("http://ollama.local:11434/v1/ ")
    assert llm_config.ai_configured(s)
    assert llm_config.client_kwargs(s) == {"base_url": "http://ollama.local:11434/v1",
                                           "api_key": llm_config.PLACEHOLDER_KEY}
    assert llm_config.server_label(s) == "ollama.local:11434"
    monkeypatch.setenv("OPENAI_API_KEY", "chave-do-gateway")
    assert llm_config.client_kwargs(s)["api_key"] == "chave-do-gateway"
    empty = compat("")
    monkeypatch.delenv("OPENAI_API_KEY")
    assert not llm_config.ai_configured(empty)
    assert "servidor de IA não informado" in llm_config.missing_reason(empty)


def test_agent_passes_base_url_to_clients(workdir, monkeypatch):
    import langchain_openai

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    seen = {}
    monkeypatch.setattr(langchain_openai, "ChatOpenAI",
                        lambda **kw: seen.setdefault("chat", kw) and None or _FakeChat())
    monkeypatch.setattr(langchain_openai, "OpenAIEmbeddings",
                        lambda **kw: seen.setdefault("emb", kw) and None or _FakeEmb())
    monkeypatch.setattr(agent_mod.HybridAgent, "_build_tools", lambda self: [])
    monkeypatch.setattr("langchain.agents.create_agent", lambda *a, **k: object())
    agent = agent_mod.build_agent(compat())
    assert seen["chat"]["base_url"] == "http://localhost:11434/v1"
    assert seen["chat"]["api_key"] == llm_config.PLACEHOLDER_KEY
    assert seen["emb"]["base_url"] == "http://localhost:11434/v1"
    assert seen["emb"]["check_embedding_ctx_length"] is False
    assert agent.status() == ("Online · llama3.1 @ localhost:11434", True)


class _FakeChat:
    pass


class _FakeEmb:
    def embed_documents(self, texts):
        return [[0.0] for _ in texts]

    def embed_query(self, text):
        return [0.0]


def test_missing_server_is_offline(workdir, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    agent = agent_mod.build_agent(compat(""))
    text, online = agent.status()
    assert not online and "servidor de IA não informado" in text


# ----------------------- ponta a ponta com servidor local --------------------- #
def test_end_to_end_with_local_server(workdir, monkeypatch, local_server):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    agent = agent_mod.build_agent(compat(local_server))
    agent.warmup()  # indexa a base usando os embeddings do servidor local
    assert agent.kb.has_vectors
    partial = []
    agent.on_token = partial.append
    assert agent.invoke("o usuário não entra") == "Resposta do servidor local."
    assert partial  # streaming funcionou
    paths = [(m, p) for m, p, _, _ in FakeOpenAIServer.requests]
    assert ("POST", "/v1/chat/completions") in paths and ("POST", "/v1/embeddings") in paths
    chat = next(b for m, p, b, _ in FakeOpenAIServer.requests if p.endswith("/chat/completions"))
    assert chat["model"] == "llama3.1" and chat["stream"] is True
    assert all(auth == f"Bearer {llm_config.PLACEHOLDER_KEY}"
               for _, _, _, auth in FakeOpenAIServer.requests)
    assert agent.usage.session.requests == 1


def test_diagnostics_against_local_server(workdir, monkeypatch, local_server):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    ok, msg = diagnostics.check_openai(compat(local_server))
    assert ok and msg.startswith("OK (127.0.0.1:")
    ok, names = diagnostics.list_models(compat(local_server))
    assert ok and names == ["llama3.1", "qwen2.5"]


def test_diagnostics_server_down(workdir, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    started = time.monotonic()
    ok, msg = diagnostics.check_openai(compat("http://127.0.0.1:9/v1"))
    assert not ok and msg.startswith("Falhou (127.0.0.1:9)")
    assert time.monotonic() - started < 20
    ok, msg = diagnostics.list_models(compat("http://127.0.0.1:9/v1"))
    assert not ok and "Não foi possível listar" in msg
    ok, msg = diagnostics.check_openai(compat(""))
    assert not ok and "endereço do servidor" in msg
    ok, msg = diagnostics.list_models(compat(""))
    assert not ok and "Configure" in msg


# --------------------------------- interface --------------------------------- #
def test_settings_dialog_provider_fields(app):
    from gui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(AppSettings())
    assert dialog.llm_provider.currentData() == "openai"
    assert not dialog.llm_base_url.isEnabled()
    dialog.llm_provider.setCurrentIndex(dialog.llm_provider.findData("compativel"))
    assert dialog.llm_base_url.isEnabled() and not dialog.base_url_hint.isHidden()
    dialog.llm_base_url.setText(" http://localhost:11434/v1 ")
    result = dialog.result_settings()
    assert result.llm_provider == "compativel" and result.llm_base_url == "http://localhost:11434/v1"
    dialog.deleteLater()


def test_settings_dialog_pick_model(app, monkeypatch, local_server):
    from gui import settings_dialog as sd
    from tests.test_gui import wait_until

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    dialog = sd.SettingsDialog(compat(local_server))
    chosen = {}

    def fake_get_item(parent, title, label, items, current, editable):
        chosen["items"] = items
        return "qwen2.5", True

    monkeypatch.setattr(sd.QInputDialog, "getItem", staticmethod(fake_get_item))
    dialog._pick_model()
    assert wait_until(app, lambda: dialog.llm_model.text() == "qwen2.5", timeout_ms=8000)
    assert chosen["items"] == ["llama3.1", "qwen2.5"]
    dialog.deleteLater()


def test_onboarding_skipped_with_compatible_server(app, monkeypatch):
    from gui import tray_app

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    stub = type("Stub", (), {})()
    stub.settings = compat()
    assert tray_app.TrayApp.should_offer_setup(stub) is False
