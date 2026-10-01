"""Retomar conversa (/continuar), captura de área da tela e retenção do histórico."""
import os
from datetime import datetime, timedelta

import pytest
from langchain_core.messages import AIMessage

import core.agent as agent_mod
from core import history
from core.config import AppSettings
from tests.fake_llm import ScriptedChatModel

CONVERSATION = """# Atendimento SupAux — 30/09/2026 10:00

### Usuário — 30/09/2026 10:00:00

Padaria Silva: erro 1045 ao entrar (CPF 529.982.247-25)

### SupAux — 30/09/2026 10:00:05

### Passos

1. Desbloqueie a conta em Admin > Usuários.

### Usuário — 30/09/2026 10:05:00

/rodar bloqueios

### SupAux — 30/09/2026 10:05:01

*Nenhuma linha retornada.*

"""


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


@pytest.fixture
def old_conversation(workdir):
    folder = workdir / "data" / "conversas"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "2026-09-30_100000.md"
    path.write_text(CONVERSATION, encoding="utf-8")
    return path


# ----------------------------- leitura e menu ------------------------------- #
def test_parse_conversation_keeps_markdown_headings(old_conversation):
    entries = history.parse_conversation(old_conversation)
    assert [who for _, who, _ in entries] == ["Usuário", "SupAux", "Usuário", "SupAux"]
    assert entries[1][2].startswith("### Passos") and "Admin > Usuários" in entries[1][2]
    assert entries[0][0] == "30/09/2026 10:00:00"


def test_continue_menu(old_conversation):
    menu = history.continue_menu(old_conversation.parent)
    assert "| 1 | 30/09/2026 10:00 | Padaria Silva: erro 1045" in menu
    assert "Nenhuma conversa" in history.continue_menu(old_conversation.parent / "nada")
    assert "Nenhuma conversa" in history.continue_menu(old_conversation.parent, old_conversation)


# ------------------------------- /continuar --------------------------------- #
def test_continue_offline(old_conversation, no_openai_key):
    agent = agent_mod.build_agent(AppSettings())
    assert "Qual conversa retomar?" in agent.invoke("/continuar")
    reply = agent.invoke("/continuar 1")
    assert "Conversa de 30/09/2026 10:00 retomada** (4 mensagens)" in reply
    assert "Padaria Silva: erro 1045" in reply and "Nenhuma linha retornada" in reply
    # nenhum arquivo extra criado só para o comando; a conversa continua no antigo
    files = sorted((old_conversation.parent).glob("*.md"))
    assert files == [old_conversation]
    agent.invoke("/buscar vpn")
    text = old_conversation.read_text(encoding="utf-8")
    assert "/buscar vpn" in text and "retomada" in text
    assert len(agent.transcript) >= 6
    assert "Não há a conversa nº 9" in agent.invoke("/continuar 9")
    assert "Uso:" in agent.invoke("/continuar abc")


def test_continue_sends_masked_context_to_llm_once(old_conversation, monkeypatch):
    import langchain_openai

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    model = ScriptedChatModel(script=[AIMessage("Entendi, vamos continuar."), AIMessage("Ok.")])
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: model)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent.invoke("/continuar 1")
    assert agent.invoke("o cliente ligou de novo") == "Entendi, vamos continuar."
    first = model.seen[0][-1].content
    assert "continua um atendimento anterior" in first and "Admin > Usuários" in first
    assert "o cliente ligou de novo" in first
    assert "529.982.247-25" not in first  # LGPD
    agent.invoke("e agora?")
    assert "continua um atendimento anterior" not in model.seen[1][-1].content  # só na 1ª


def test_reset_drops_resume_context(old_conversation, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent.invoke("/continuar 1")
    agent.reset()
    assert agent._resume_context is None and agent._history_file is None


# -------------------------------- retenção ---------------------------------- #
def test_purge_old(tmp_path):
    folder = tmp_path / "conversas"
    folder.mkdir()
    now = datetime(2026, 10, 1, 12, 0)
    for name in ("2026-01-01_090000.md", "2026-09-25_090000.md", "2026-09-25_090000_2.md",
                 "anotacoes_minhas.md"):
        (folder / name).write_text("x", encoding="utf-8")
    assert history.purge_old(folder, 0, now) == 0
    assert history.purge_old(folder, 30, now) == 1
    assert sorted(p.name for p in folder.glob("*.md")) == [
        "2026-09-25_090000.md", "2026-09-25_090000_2.md", "anotacoes_minhas.md"]
    assert history.purge_old(folder, 3, now) == 2  # arquivos fora do padrão ficam
    assert history.purge_old(tmp_path / "nao_existe", 3, now) == 0


def test_retention_applied_at_startup(workdir, no_openai_key):
    folder = workdir / "data" / "conversas"
    folder.mkdir(parents=True)
    old = (datetime.now() - timedelta(days=100)).strftime("%Y-%m-%d_%H%M%S")
    (folder / f"{old}.md").write_text("# velho", encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings(history_retention_days=90))
    notice = agent.warmup()
    assert "1 conversa(s) com mais de 90 dias apagada(s)" in notice
    assert not list(folder.glob("*.md"))


def test_settings_dialog_retention(app):
    from gui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(AppSettings(history_retention_days=180))
    assert dialog.retention.value() == 180
    dialog.retention.setValue(0)
    assert dialog.retention.text() == "nunca"
    assert dialog.result_settings().history_retention_days == 0
    dialog.deleteLater()


# ---------------------------- captura de tela ------------------------------- #
def test_region_selector_crop_and_cancel(app):
    from PyQt6.QtCore import QPoint, QRect
    from PyQt6.QtGui import QColor, QPixmap

    from gui.screen_capture import RegionSelector

    pixmap = QPixmap(200, 100)
    pixmap.fill(QColor("red"))
    selector = RegionSelector(pixmap, QRect(0, 0, 200, 100))
    got, cancelled = [], []
    selector.captured.connect(got.append)
    selector.cancelled.connect(lambda: cancelled.append(True))
    selector._origin, selector._current = QPoint(10, 10), QPoint(60, 40)
    assert selector.selection() == QRect(QPoint(10, 10), QPoint(60, 40)).normalized()
    selector.grab()  # pinta sem erro (véu + área selecionada)
    selector.finish()
    assert got and got[0].width() == 51 and got[0].height() == 31
    assert got[0].pixelColor(5, 5) == QColor("red")

    tiny = RegionSelector(pixmap, QRect(0, 0, 200, 100))
    tiny.cancelled.connect(lambda: cancelled.append(True))
    tiny._origin, tiny._current = QPoint(5, 5), QPoint(7, 7)  # clique sem arrastar
    tiny.finish()
    assert cancelled == [True]


def test_region_selector_hidpi_crop(app):
    from PyQt6.QtCore import QPoint, QRect
    from PyQt6.QtGui import QColor, QPixmap

    from gui.screen_capture import RegionSelector

    pixmap = QPixmap(400, 200)  # tela com escala 200%: o dobro de pixels
    pixmap.fill(QColor("blue"))
    selector = RegionSelector(pixmap, QRect(0, 0, 200, 100))
    selector.resize(200, 100)
    image = selector.crop(QRect(QPoint(0, 0), QPoint(49, 24)))
    assert (image.width(), image.height()) == (100, 50)


def test_chat_capture_attaches_image(app, monkeypatch):
    from PyQt6.QtCore import QRect
    from PyQt6.QtGui import QColor, QImage, QPixmap

    import gui.chat_window as cw
    from tests.test_gui import EchoAgent, wait_until

    pixmap = QPixmap(100, 80)
    pixmap.fill(QColor("green"))
    monkeypatch.setattr(cw, "grab_screen_under_cursor", lambda: (pixmap, QRect(0, 0, 100, 80)))
    window = cw.ChatWindow(EchoAgent())
    try:
        window.show()
        window.capture_screen()
        assert not window.isVisible()  # sai da frente para não aparecer no print
        assert wait_until(app, lambda: window._selector is not None)
        image = QImage(40, 30, QImage.Format.Format_RGB32)
        image.fill(QColor("green"))
        window._selector.captured.emit(image)
        assert window.isVisible() and len(window._pending_images) == 1
        window._selector.close()
    finally:
        window.shutdown()
        window.deleteLater()


def test_chat_capture_unavailable(app, monkeypatch):
    import gui.chat_window as cw
    from tests.test_gui import EchoAgent

    monkeypatch.setattr(cw, "grab_screen_under_cursor", lambda: None)
    window = cw.ChatWindow(EchoAgent())
    try:
        window._start_capture()
        assert "Print Screen" in window._bubbles[-1].raw_text
    finally:
        window.shutdown()
        window.deleteLater()


def test_tray_has_capture_action(app):
    from gui import tray_app

    source = open(tray_app.__file__, encoding="utf-8").read()
    assert "Capturar área da tela…" in source and "self.chat.capture_screen" in source
    assert os.path.exists(tray_app.__file__)
