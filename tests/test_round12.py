"""Salvar resposta na base, /salvar-consulta e atalho do texto copiado."""
from datetime import datetime

import pytest

import core.agent as agent_mod
from core import solutions
from core.config import AppSettings
from rag.retrieval import KnowledgeBase
from tests.conftest import pg_settings
from tools import saved_queries as saved
from tools.database_tools import QueryResult

NOW = datetime(2026, 10, 1, 9, 30)


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


# ------------------------- salvar resposta na base ------------------------- #
def test_save_solution_writes_searchable_article(workdir):
    kb = workdir / "data" / "knowledge_base"
    path = solutions.save_solution(kb, "  Erro 1045 no  login ", "usuário não entra: erro 1045",
                                   "Desbloqueie a conta em Admin > Usuários.", now=NOW)
    assert path == kb / "solucoes" / "2026-10-01_erro_1045_no_login.md"
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# Erro 1045 no login\n")
    assert "## Problema\n\nusuário não entra: erro 1045" in text
    assert "## Solução\n\nDesbloqueie a conta" in text
    again = solutions.save_solution(kb, "Erro 1045 no login", "", "Outra", now=NOW)
    assert again.name.endswith("_2.md") and "## Problema" not in again.read_text(encoding="utf-8")

    base = KnowledgeBase(str(kb))
    base.reindex()
    top = base.search("desbloquear conta admin usuários erro 1045")[0]
    assert top.chunk.source.startswith("solucoes/")


def test_tray_save_solution(app, workdir, monkeypatch):
    from gui import tray_app

    messages, refreshed = [], []

    class FakeChat:
        def add_message(self, text, role):
            messages.append((role, text))

        def refresh_knowledge_base(self):
            refreshed.append(True)

    stub = type("Stub", (), {})()
    stub.chat = FakeChat()
    stub._kb_folders_signature = lambda: frozenset()
    stub.settings = AppSettings(knowledge_base_dir=str(workdir / "data" / "knowledge_base"))
    asked = {}

    def fake_get_text(parent, title, label, text=""):
        asked["default"] = text
        return "Impressora fiscal travada", True

    monkeypatch.setattr(tray_app.QInputDialog, "getText", staticmethod(fake_get_text))
    tray_app.TrayApp.save_solution(stub, "a impressora fiscal " + "x" * 100, "Reinicie o spooler.")
    assert asked["default"].endswith("…") and len(asked["default"]) == 78
    saved_files = list((workdir / "data" / "knowledge_base" / "solucoes").glob("*.md"))
    assert len(saved_files) == 1 and "impressora_fiscal_travada" in saved_files[0].name
    assert messages[-1][0] == "bot" and "Salvo na base" in messages[-1][1]
    assert refreshed == [True]

    monkeypatch.setattr(tray_app.QInputDialog, "getText",
                        staticmethod(lambda *a, **k: ("", False)))  # cancelou
    tray_app.TrayApp.save_solution(stub, "q", "a")
    assert len(messages) == 1 and refreshed == [True]


def test_only_real_answers_offer_save(app):
    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    window = ChatWindow(EchoAgent())
    try:
        emitted = []
        window.save_solution_requested.connect(lambda q, a: emitted.append((q, a)))
        window._last_question = "como resolver o erro 42?"
        window._on_response("Reinicie o serviço.")
        bubble = window.add_message("aviso", "bot")
        assert bubble.question is None  # avisos/comandos não oferecem "Salvar"
        answer = [b for b in window.findChildren(type(bubble)) if b.question][0]
        answer.save_requested.emit()
        assert emitted == [("como resolver o erro 42?", "Reinicie o serviço.")]
    finally:
        window.shutdown()
        window.deleteLater()


# ------------------------------ /salvar-consulta --------------------------- #
def test_save_query_validations(tmp_path):
    sql = "SELECT login FROM usuarios WHERE bloqueado"
    assert "Uso:" in solutions.save_query(sql, "", tmp_path)
    assert "Nome inválido" in solutions.save_query(sql, "Nome-Ruim", tmp_path)
    assert "Nenhum `/sql`" in solutions.save_query("", "bloqueados", tmp_path)
    assert "⛔" in solutions.save_query("DELETE FROM usuarios", "apagar", tmp_path)

    reply = solutions.save_query(sql + ";", "BLOQUEADOS Usuários   bloqueados agora", tmp_path)
    assert "/rodar bloqueados" in reply
    assert (tmp_path / "bloqueados.sql").read_text(encoding="utf-8") == (
        "-- Usuários bloqueados agora\nSELECT login FROM usuarios WHERE bloqueado\n")
    assert "Já existe" in solutions.save_query(sql, "bloqueados", tmp_path)

    solutions.save_query(sql, "sem_descricao", tmp_path)
    loaded = saved.load_saved_queries(tmp_path)
    assert loaded["sem_descricao"].description == "Sem descricao"
    assert loaded["bloqueados"].description == "Usuários bloqueados agora"


def test_save_query_command_uses_last_sql(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "Nenhum `/sql`" in agent.invoke("/salvar-consulta teste")
    agent._keep("sql", "SELECT 1 AS um")(QueryResult(["um"], [(1,)], False))
    assert "/rodar teste" in agent.invoke("/salvar-consulta teste Só um teste")
    assert "teste" in agent.invoke("/consultas")


@pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
def test_save_query_after_real_sql(workdir, no_openai_key):
    cfg = pg_settings()
    agent = agent_mod.build_agent(AppSettings(
        save_history=False, pg_host=cfg["host"], pg_port=cfg["port"],
        pg_database=cfg["database"], pg_user=cfg["readonly_user"]))
    agent.invoke("/sql SELECT 42 AS resposta")
    agent.invoke("/sql DROP TABLE x")  # bloqueada: não vira a "última consulta"
    assert "/rodar resposta" in agent.invoke("/salvar-consulta resposta A resposta")
    assert "42" in agent.invoke("/rodar resposta")


# ------------------------ atalho do texto copiado -------------------------- #
def test_clipboard_hotkey_setting_roundtrip(app, workdir):
    from gui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(AppSettings())
    assert dialog.clipboard_hotkey.text() == "<ctrl>+<alt>+<space>"
    dialog.clipboard_hotkey.setText(" <ctrl>+<shift>+<k> ")
    assert dialog.result_settings().clipboard_hotkey == "<ctrl>+<shift>+<k>"
    dialog.deleteLater()


def test_clipboard_hotkey_is_ui_only():
    from gui.tray_app import _UI_ONLY_FIELDS, _agent_fields

    assert "clipboard_hotkey" in _UI_ONLY_FIELDS
    assert "clipboard_hotkey" not in _agent_fields(AppSettings())


def test_apply_hotkey_registers_both(app):
    from gui import tray_app

    class FakeHotkey:
        def __init__(self):
            self.combination = None

        def register(self, combo):
            self.combination = combo

        def unregister(self):
            self.combination = None

    tips = []
    stub = type("Stub", (), {})()
    stub.hotkey, stub.clip_hotkey, stub._status_text = FakeHotkey(), FakeHotkey(), ""
    stub.tray = type("T", (), {"setToolTip": lambda self, t: tips.append(t)})()
    stub._update_tooltip = lambda: tray_app.TrayApp._update_tooltip(stub)

    stub.settings = AppSettings()
    tray_app.TrayApp._apply_hotkey(stub)
    assert stub.clip_hotkey.combination == "<ctrl>+<alt>+<space>"
    assert "Texto copiado: Ctrl+Alt+Space" in tips[-1]

    stub.settings = AppSettings(clipboard_hotkey="")  # vazio: desligado
    tray_app.TrayApp._apply_hotkey(stub)
    assert stub.clip_hotkey.combination is None and stub.hotkey.combination

    stub.settings = AppSettings(hotkey_enabled=False)
    tray_app.TrayApp._apply_hotkey(stub)
    assert stub.clip_hotkey.combination is None and stub.hotkey.combination is None
