"""Prints de tela para a IA, modelos de resposta e consulta a outro perfil de banco."""
import base64
from datetime import datetime
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

import core.agent as agent_mod
from core import templates
from core.config import AppSettings
from core.db_profiles import DbProfile, store_profiles
from tests.conftest import pg_settings
from tests.fake_llm import ScriptedChatModel

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def use_script(monkeypatch, *messages):
    import langchain_openai

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    model = ScriptedChatModel(script=list(messages))
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: model)
    return model


# ------------------------------- imagens ----------------------------------- #
def test_image_is_sent_to_the_model_as_multimodal_content(workdir, monkeypatch):
    model = use_script(monkeypatch, AIMessage("Erro 1045: conta bloqueada."))
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert agent.invoke("o que é isso?", images=[PNG]) == "Erro 1045: conta bloqueada."
    content = model.seen[0][-1].content
    assert content[0] == {"type": "text", "text": "o que é isso?"}
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,iVBOR")
    assert "imagem(ns) anexada(s)" in agent.transcript[0][2]  # histórico registra o anexo


def test_image_without_text_gets_a_default_instruction(workdir, monkeypatch):
    model = use_script(monkeypatch, AIMessage("ok"))
    agent_mod.build_agent(AppSettings(save_history=False)).invoke("", images=[PNG] * 5)
    content = model.seen[0][-1].content
    assert "print de tela" in content[0]["text"]
    assert len(content) == 1 + agent_mod.MAX_IMAGES  # excesso de imagens é descartado


def test_image_offline_explains_it_cannot_read_images(workdir, no_openai_key, monkeypatch):
    monkeypatch.setattr(agent_mod.ocr, "find_tesseract", lambda *a, **k: None)  # sem o Tesseract (0.85)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    reply = agent.invoke("erro 1045", images=[PNG])
    assert "Sem IA não consigo ler imagens" in reply and "manual_login.md" in reply
    assert "Sem IA não consigo ler imagens" in agent.invoke("", images=[PNG])
    assert "ignoradas" in agent.invoke("/ajuda", images=[PNG])


# --------------------------- modelos de resposta --------------------------- #
@pytest.fixture
def templates_dir(workdir):
    folder = workdir / "data" / "modelos"
    folder.mkdir(parents=True)
    (folder / "resolvido.md").write_text(
        "# Chamado resolvido\nOlá, {cliente}! O chamado {protocolo} foi resolvido em {data}.",
        encoding="utf-8")
    (folder / "sem_titulo.md").write_text("Texto simples sem campos.", encoding="utf-8")
    return folder


def test_templates_catalog_and_render(templates_dir):
    loaded = templates.load_templates()
    assert loaded["resolvido"].title == "Chamado resolvido"
    assert loaded["resolvido"].fields == ["cliente", "protocolo"]  # data é automática
    text = templates.render(loaded["resolvido"], {"cliente": "Maria"},
                            now=datetime(2026, 10, 1, 9, 30))
    assert text == "Olá, Maria! O chamado {protocolo} foi resolvido em 01/10/2026."
    catalog = templates.catalog(loaded)
    assert "`resolvido`" in catalog and "`sem_titulo`" in catalog


def test_template_commands(templates_dir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "`cliente`" in agent.invoke("/modelos")
    reply = agent.invoke('/modelo resolvido cliente="Maria Silva" protocolo=987')
    assert reply.startswith("Olá, Maria Silva! O chamado 987 foi resolvido em")
    assert "não encontrado" in agent.invoke("/modelo inexistente")
    assert "Uso:" in agent.invoke("/modelo")


def test_shipped_templates_are_valid():
    shipped = templates.load_templates(Path(__file__).resolve().parent.parent / "data/modelos")
    assert {"chamado_resolvido", "aguardando_cliente", "senha_bloqueada"} <= set(shipped)
    assert all(t.title and "cliente" in t.fields for t in shipped.values())


def test_llm_can_fill_a_template(templates_dir, monkeypatch):
    model = use_script(
        monkeypatch,
        AIMessage("", tool_calls=[{"name": "usar_modelo_resposta", "id": "t1", "args": {
            "nome": "resolvido", "campos": {"cliente": "João", "protocolo": "55"}}}]),
        AIMessage("Segue a resposta pronta."),
    )
    agent_mod.build_agent(AppSettings(save_history=False)).invoke("responda ao João, prot 55")
    tool_output = next(m.content for m in model.seen[1] if m.type == "tool")
    assert tool_output.startswith("Olá, João! O chamado 55 foi resolvido em")


# ------------------------ consulta a outro perfil -------------------------- #
def two_profiles(**overrides) -> AppSettings:
    s = AppSettings(save_history=False, **overrides)
    store_profiles(s, [DbProfile("Produção", "127.0.0.1", 1, "erp", "leitor"),
                       DbProfile("Homologação", "127.0.0.2", 2, "erp_h", "leitor_h")],
                   "Produção")
    return s


def test_db_cfg_for_other_profile_without_switching(workdir, no_openai_key):
    agent = agent_mod.build_agent(two_profiles())
    cfg = agent._db_cfg_for("homologacao")
    assert (cfg.host, cfg.database, cfg.profile) == ("127.0.0.2", "erp_h", "Homologação")
    assert cfg.password_env == "PG_PASSWORD_HOMOLOGACAO"
    assert agent.db_cfg.profile == "Produção"  # o ativo não mudou
    assert agent._db_cfg_for("") is agent.db_cfg
    assert "não existe" in agent._db_cfg_for("teste")


PG = pg_settings()


@pytest.mark.skipif(PG is None, reason="SUPAUX_TEST_PG_HOST não definido")
def test_llm_queries_another_profile(workdir, monkeypatch):
    s = AppSettings(save_history=False)
    store_profiles(s, [DbProfile("Produção", "127.0.0.1", 1, "x", "y"),  # inacessível
                       DbProfile("Homologação", PG["host"], PG["port"], PG["database"],
                                 PG["readonly_user"])], "Produção")
    model = use_script(
        monkeypatch,
        AIMessage("", tool_calls=[{"name": "consultar_banco", "id": "q1", "args": {
            "sql": "SELECT login FROM usuarios ORDER BY id", "perfil": "Homologação"}}]),
        AIMessage("feito"),
    )
    agent_mod.build_agent(s).invoke("quais logins existem em homologação?")
    tool_output = next(m.content for m in model.seen[1] if m.type == "tool")
    assert "maria" in tool_output and "joao" in tool_output


# ---------------------------------- GUI ------------------------------------ #
@pytest.fixture(scope="module")
def app():
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_image_to_png_downscales_large_screenshots(app):
    from PyQt6.QtGui import QImage

    from gui.chat_window import MAX_IMAGE_SIDE, image_to_png

    big = QImage(4000, 1000, QImage.Format.Format_RGB32)
    big.fill(0xFFFFFF)
    small = QImage.fromData(image_to_png(big))
    assert (small.width(), small.height()) == (MAX_IMAGE_SIDE, MAX_IMAGE_SIDE // 4)


def test_paste_image_attaches_and_sends_with_message(app):
    from PyQt6.QtCore import QMimeData
    from PyQt6.QtGui import QImage

    from gui.chat_window import ChatWindow
    from tests.test_gui import wait_until

    received = []

    class ImageAgent:
        confirm_email = on_progress = on_token = None

        def invoke(self, message, images=None):
            received.append((message, images))
            return "ok"

        def reset(self):
            pass

    chat = ChatWindow(ImageAgent())
    try:
        mime = QMimeData()
        image = QImage(10, 10, QImage.Format.Format_RGB32)
        image.fill(0)
        mime.setImageData(image)
        assert chat.input.canInsertFromMimeData(mime)
        chat.input.insertFromMimeData(mime)          # Ctrl+V com print
        assert chat.input.toPlainText() == ""         # não vira texto
        assert chat.send_btn.isEnabled()              # dá para enviar só a imagem
        assert not chat.attachments_bar.isHidden()
        chat.send_message()
        assert wait_until(app, lambda: received)
        message, images = received[0]
        assert message == "" and len(images) == 1 and images[0].startswith(b"\x89PNG")
        assert chat.attachments_bar.isHidden()        # anexos consumidos no envio
        user_bubble = [b for b in chat._bubbles if b.role == "user"][-1]
        assert "imagem(ns) anexada(s)" in user_bubble.raw_text
    finally:
        chat.shutdown()
        chat.deleteLater()
        app.processEvents()
