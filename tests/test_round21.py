"""Ajuda por tema, novidades da versão e consistência ajuda × comandos × versão."""
import re
from pathlib import Path

import pytest

import core.agent as agent_mod
from core import completion, whatsnew
from core import help as command_help
from core.config import APP_VERSION, AppSettings

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


# ---------------------------------- ajuda ----------------------------------- #
def test_every_command_is_documented():
    source = (ROOT / "core" / "agent.py").read_text(encoding="utf-8")
    handled = set(re.findall(r'cmd == "(/[\w-]+)"', source))
    for group in re.findall(r"cmd in \(([^)]*)\)", source):
        handled |= set(re.findall(r'"(/[\w-]+)"', group))
    handled -= {"/help", "/?"}  # apelidos de /ajuda
    documented = {usage.split()[0] for _, _, cmds in command_help.TOPICS for usage, _ in cmds}
    assert handled - documented == set(), "comandos sem ajuda"
    assert documented - handled - {"/ajuda"} == set(), "ajuda de comando que não existe"


def test_short_help_lists_topics():
    text = command_help.short_help()
    assert text.startswith("**Comandos disponíveis**")
    for key, title, _ in command_help.TOPICS:
        assert f"(`/ajuda {key}`)" in text and title in text
    assert "`/rodar`" in text and "Tab completa" in text


def test_topic_help():
    banco = command_help.topic_help("banco")
    assert banco.startswith("### 🗄 Banco") and "`/exportar [xlsx\\|csv]`" in banco
    assert "/buscar" not in banco
    assert command_help.topic_help("Relatórios").startswith("### 📊")  # pelo título, sem acento
    assert command_help.topic_help("/rodar").startswith("### 🗄")      # pelo comando
    assert command_help.topic_help("e-mail").startswith("### ✉")
    assert "Não conheço o tema `xyz`" in command_help.topic_help("xyz")
    everything = command_help.topic_help("tudo")
    assert everything.count("### ") == len(command_help.TOPICS)


def test_full_help_still_feeds_autocomplete():
    rows = completion.commands_from_help(command_help.full_help())
    commands = {c for c, _, _ in rows}
    assert {"/email", "/nota", "/novidades", "/ajuda"} <= commands
    usage = dict((c, u) for c, u, _ in rows)
    assert usage["/email"] == "<dest> | <assunto> | <texto>"


def test_help_commands(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "(`/ajuda banco`)" in agent.invoke("/ajuda")
    assert agent.invoke("/ajuda atendimento").startswith("### 🎧 Atendimento")
    assert agent.invoke("/help") == agent.invoke("/ajuda")


def test_f1_opens_help(app):
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QKeySequence, QShortcut

    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    window = ChatWindow(EchoAgent())
    try:
        sent = []
        window._request.disconnect()
        window._request.connect(lambda text, images: sent.append(text))
        f1 = [s for s in window.findChildren(QShortcut) if s.key() == QKeySequence(Qt.Key.Key_F1)]
        assert len(f1) == 1
        f1[0].activated.emit()
        assert sent == ["/ajuda"]
        window._set_busy(False)
    finally:
        window.shutdown()
        window.deleteLater()


# -------------------------------- novidades --------------------------------- #
CHANGELOG = """# Novidades

## 0.3.0
- C

## 0.2.0
- B

## 0.1.0
- A
"""


def test_changelog_matches_app_version():
    sections = whatsnew.parse_changelog(whatsnew.changelog_path().read_text(encoding="utf-8"))
    assert sections[0][0] == APP_VERSION, "atualize o CHANGELOG.md junto com APP_VERSION"
    versions = [whatsnew._version_key(v) for v, _ in sections]
    assert versions == sorted(versions, reverse=True)
    assert all(body.startswith("- ") for _, body in sections)


def test_notes_since():
    assert whatsnew.notes_since(CHANGELOG, "0.1.0", "0.3.0") == (
        "**Versão 0.3.0**\n\n- C\n\n**Versão 0.2.0**\n\n- B")
    assert whatsnew.notes_since(CHANGELOG, "0.3.0", "0.3.0") == ""
    assert "e mais 1 versão(ões)" in whatsnew.notes_since(CHANGELOG, "0.0.1", "0.3.0", limit=2)
    assert whatsnew._version_key("0.10.0") > whatsnew._version_key("0.9.0")


def test_check_update(tmp_path, monkeypatch):
    seen = tmp_path / "data" / "versao_vista.txt"
    monkeypatch.setattr(whatsnew, "_read_changelog", lambda: CHANGELOG)
    assert whatsnew.check_update("0.2.0", seen) is None  # primeira instalação
    assert seen.read_text(encoding="utf-8") == "0.2.0"
    assert whatsnew.check_update("0.2.0", seen) is None  # mesma versão
    news = whatsnew.check_update("0.3.0", seen)
    assert "atualizado para a versão 0.3.0" in news and "- C" in news and "- B" not in news
    assert whatsnew.check_update("0.3.0", seen) is None  # mostrado só uma vez


def test_novidades_command_and_startup_notice(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    text = agent.invoke("/novidades")
    assert text.startswith("## Novidades do SupAux") and f"**Versão {APP_VERSION}**" in text
    assert "/novidades tudo" in text
    assert text.count("**Versão") == 3
    assert agent.invoke("/novidades tudo").count("**Versão") > 3

    (workdir / "data" / "versao_vista.txt").write_text("0.19.0", encoding="utf-8")
    notice = agent.warmup()
    assert f"atualizado para a versão {APP_VERSION}" in notice
    assert f"**Versão {APP_VERSION}**" in notice and "**Versão 0.19.0**" not in notice
    assert "atualizado" not in (agent.warmup() or "")


def test_build_script_ships_changelog_and_playbooks():
    script = (ROOT / "scripts" / "build_exe.py").read_text(encoding="utf-8")
    assert "CHANGELOG.md" in script and '"roteiros"' in script
