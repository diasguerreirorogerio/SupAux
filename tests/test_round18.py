"""Autocompletar no campo, /procurar e /diagnostico."""
import pytest

import core.agent as agent_mod
from core import completion, notes
from core.config import AppSettings
from tests.conftest import pg_settings


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


CATALOG = completion.Catalog(
    commands=[("/rodar", "<nome>", "Executa uma consulta salva"),
              ("/relatorio", "[mês]", "Relatório do mês"),
              ("/ajuda", "", "Mostra esta ajuda")],
    args={"/rodar": [("sessoes_lentas", "Lentas"), ("bloqueios", "Bloqueios"),
                     ("sessoes_do_usuario", "Do usuário")],
          "/cliente": [("Padaria Silva", "2 nota(s)"), ("Mercado São João", "1 nota(s)")],
          "/nota": [("Padaria Silva", "2 nota(s)")]},
)


# ------------------------------ sugestões ----------------------------------- #
def test_commands_from_help_parses_the_real_help():
    commands = {c for c, _, _ in completion.commands_from_help(agent_mod.HELP_TEXT)}
    assert {"/rodar", "/buscar", "/procurar", "/diagnostico", "/log", "/ajuda"} <= commands
    rows = {c: (u, d) for c, u, d in completion.commands_from_help(agent_mod.HELP_TEXT)}
    assert rows["/email"][0].startswith("<dest> | <assunto>")  # "\|" vira "|"
    assert "`" not in rows["/rodar"][1]


def test_suggest_commands():
    assert completion.suggest("oi", CATALOG) == []
    assert completion.suggest("/r\nx", CATALOG) == []
    found = completion.suggest("/r", CATALOG)
    assert [s.insert for s in found] == ["/rodar ", "/relatorio "]
    assert found[0].label == "/rodar <nome>" and found[0].detail == "Executa uma consulta salva"
    assert completion.suggest("/ajuda", CATALOG) == []  # já completo


def test_suggest_arguments():
    names = [s.label for s in completion.suggest("/rodar sess", CATALOG)]
    assert names == ["sessoes_lentas", "sessoes_do_usuario"]
    contains = [s.label for s in completion.suggest("/rodar usuario", CATALOG)]
    assert contains == ["sessoes_do_usuario"]  # também acha no meio do nome
    assert completion.suggest("/rodar bloqueios ", CATALOG) == []  # já escolhido
    assert completion.suggest("/rodar sessoes_lentas minutos", CATALOG) == []
    assert completion.suggest("/buscar x", CATALOG) == []  # comando sem nomes
    assert len(completion.suggest("/rodar ", CATALOG)) == 3


def test_suggest_multiword_clients():
    found = completion.suggest("/cliente mercado sao", CATALOG)  # sem acento e com espaço
    assert [s.insert for s in found] == ["/cliente Mercado São João "]
    note = completion.suggest("/nota pad", CATALOG)
    assert note[0].insert == "/nota Padaria Silva | "
    assert completion.suggest("/nota Padaria Silva | texto", CATALOG) == []


def test_agent_catalog(workdir, no_openai_key):
    (workdir / "data" / "consultas").mkdir(parents=True, exist_ok=True)
    (workdir / "data" / "consultas" / "bloqueios.sql").write_text(
        "-- Bloqueios\nSELECT 1", encoding="utf-8")
    notes.add_note("Padaria Silva | teste")
    catalog = agent_mod.build_agent(AppSettings(save_history=False)).completion_catalog()
    assert ("bloqueios", "Bloqueios") in catalog.args["/rodar"]
    assert catalog.args["/cliente"] == [("Padaria Silva", "1 nota(s)")]
    assert catalog.args["/banco"][0][0] == "Padrão"
    assert any(c == "/procurar" for c, _, _ in catalog.commands)


# ------------------------------- popup (GUI) -------------------------------- #
def test_completion_popup_flow(app):
    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QKeyEvent

    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    window = ChatWindow(EchoAgent())
    try:
        window.show()
        window._set_catalog(CATALOG)
        popup = window.completer
        window.input.setPlainText("/r")
        assert popup.isVisible() and popup.count() == 2
        down = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Down, Qt.KeyboardModifier.NoModifier)
        window.input.keyPressEvent(down)
        assert popup.currentRow() == 1
        tab = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier)
        assert window.input.event(tab)
        assert window.input.toPlainText() == "/relatorio "
        assert not popup.isVisible()  # /relatorio não tem nomes no catálogo de teste

        window.input.setPlainText("/rodar ")
        assert popup.isVisible() and popup.count() == 3
        popup.accept_current()
        assert window.input.toPlainText() == "/rodar sessoes_lentas "
        window.input.setPlainText("/r")
        window._on_escape()  # Esc com sugestões: fecha só a lista
        assert not popup.isVisible() and window.isVisible()
        window.input.setPlainText("")
        assert not popup.isVisible()
    finally:
        window.shutdown()
        window.deleteLater()


def test_up_down_still_browse_history_without_popup(app):
    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QKeyEvent

    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    window = ChatWindow(EchoAgent())
    try:
        window.input.remember("pergunta anterior")
        window.input.setPlainText("")
        up = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Up, Qt.KeyboardModifier.NoModifier)
        window.input.keyPressEvent(up)
        assert window.input.toPlainText() == "pergunta anterior"
    finally:
        window.shutdown()
        window.deleteLater()


def test_worker_sends_catalog(app):
    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent, wait_until

    class CatalogAgent(EchoAgent):
        def completion_catalog(self):
            return CATALOG

    window = ChatWindow(CatalogAgent())
    try:
        assert wait_until(app, lambda: window.completer.catalog is CATALOG)
    finally:
        window.shutdown()
        window.deleteLater()


# ------------------------------- /procurar ---------------------------------- #
def test_search_everything(workdir, no_openai_key):
    data = workdir / "data"
    (data / "consultas").mkdir(parents=True, exist_ok=True)
    (data / "consultas" / "certificados.sql").write_text(
        "-- Certificados vencendo\nSELECT 1", encoding="utf-8")
    (data / "modelos").mkdir(parents=True, exist_ok=True)
    (data / "modelos" / "renovar.md").write_text(
        "# Renovação\nSeu certificado vence em {data}.", encoding="utf-8")
    (data / "roteiros").mkdir(parents=True, exist_ok=True)
    (data / "roteiros" / "cert.md").write_text("# Certificado A1\n\n1. Importe o .pfx.",
                                               encoding="utf-8")
    notes.add_note("Padaria Silva | trocou o CERTIFICADO ontem")
    (data / "knowledge_base" / "cert.md").write_text(
        "# Certificado digital\n\nComo importar o certificado A1 no sistema.", encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings())
    agent.invoke("o certificado venceu")  # vira conversa anterior
    agent.reset()

    text = agent.invoke("/procurar certificado")
    assert "📚 Base de conhecimento" in text and "cert.md" in text
    assert "`certificados` — Certificados vencendo" in text
    assert "`renovar` — Renovação" in text and "`cert` — Certificado A1" in text
    assert "📝 Notas de clientes" in text and "Padaria Silva" in text
    assert "💬 Conversas anteriores" in text
    assert "Uso:" in agent.invoke("/procurar")
    assert "Nada encontrado" in agent.invoke("/procurar xyzzyinexistente")


# ------------------------------ /diagnostico -------------------------------- #
def test_diagnostics_offline(workdir, no_openai_key, monkeypatch):
    from core import diagnostics

    monkeypatch.setattr(diagnostics, "check_postgres",
                        lambda s: (False, "não foi possível conectar"))
    agent = agent_mod.build_agent(AppSettings(save_history=False, team_folder=str(workdir / "x")))
    text = agent.invoke("/diagnostico")
    assert "## Diagnóstico do SupAux" in text
    assert "| ⚠ | IA (OpenAI) | sem chave OpenAI" in text
    assert "| ❌ | Banco (Padrão) | não foi possível conectar |" in text
    assert "| ⚠ | E-mail (SMTP) | não configurado" in text
    assert "| ✅ | Base de conhecimento |" in text
    assert "| ❌ | Pasta da equipe | inacessível" in text
    assert "| ✅ | Pasta data/ | gravável |" in text
    assert "2 problema(s)" in text
    assert not (workdir / "data" / ".teste_escrita").exists()


def test_diagnostics_all_good(workdir, monkeypatch):
    from core import diagnostics

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(agent_mod.HybridAgent, "_build_graph", lambda self: None)
    monkeypatch.setattr(diagnostics, "check_openai", lambda s: (True, "OK: modelo respondendo."))
    monkeypatch.setattr(diagnostics, "check_postgres", lambda s: (True, "Conectado."))
    monkeypatch.setattr(diagnostics, "check_smtp", lambda s: (True, "Autenticado."))
    (workdir / ".env").write_text("OPENAI_API_KEY=sk-test", encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings(save_history=False, smtp_host="smtp.x"))
    text = agent.invoke("/diagnostico")
    assert "✅ Tudo certo." in text and "| ✅ | Arquivo .env | encontrado |" in text
    assert "| ✅ | E-mail (SMTP) | Autenticado. |" in text


@pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
def test_diagnostics_with_real_database(workdir, no_openai_key):
    cfg = pg_settings()
    agent = agent_mod.build_agent(AppSettings(
        save_history=False, pg_host=cfg["host"], pg_port=cfg["port"],
        pg_database=cfg["database"], pg_user=cfg["readonly_user"]))
    assert "| ✅ | Banco (Padrão) | Conectado como" in agent.invoke("/diagnostico")
