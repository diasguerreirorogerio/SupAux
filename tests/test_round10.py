"""Novos formatos na base (HTML, .eml, .xlsx), pasta da equipe e ícone com status."""
from pathlib import Path

import pytest

import core.agent as agent_mod
from core import templates
from core.config import AppSettings
from rag.ingestion import SUPPORTED_EXTENSIONS, html_to_text, load_chunks
from rag.retrieval import KnowledgeBase
from tools import saved_queries as saved

EML = (
    "From: Maria <maria@cliente.com.br>\r\n"
    "To: suporte@empresa.com\r\n"
    "Subject: Impressora fiscal travada\r\n"
    "Date: Mon, 28 Sep 2026 10:00:00 -0300\r\n"
    "Content-Type: text/plain; charset=utf-8\r\n"
    "\r\n"
    "A impressora fiscal travou após a atualização. Resolvemos reiniciando o spooler.\r\n"
)


# ------------------------------- formatos ---------------------------------- #
def test_html_to_text_skips_scripts_and_keeps_table_cells():
    text = html_to_text(
        "<html><head><title>x</title><style>p{}</style></head><body>"
        "<h1>Erro 1045</h1><script>alert(1)</script><p>Conta bloqueada</p>"
        "<table><tr><td>Código</td><td>Ação</td></tr></table></body></html>")
    assert "Erro 1045" in text and "Conta bloqueada" in text
    assert "alert" not in text and "p{}" not in text
    assert "Código | Ação" in text


def test_new_formats_are_indexed_and_searchable(workdir):
    openpyxl = pytest.importorskip("openpyxl")
    kb = workdir / "data" / "knowledge_base"
    (kb / "wiki.html").write_text(
        "<html><body><h2>VPN</h2><p>Para o erro 809 libere a porta UDP 500.</p></body></html>",
        encoding="utf-8")
    (kb / "chamado.eml").write_bytes(EML.encode("utf-8"))
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Códigos"
    ws.append(["Código", "Significado"])
    ws.append(["E-771", "Certificado digital vencido"])
    wb.create_sheet("Vazia")
    wb.save(kb / "erros.xlsx")

    assert {".html", ".eml", ".xlsx"} <= set(SUPPORTED_EXTENSIONS)
    base = KnowledgeBase(str(kb))
    report = base.reindex()
    assert not report.errors
    sources = {c.source for c in load_chunks()}
    assert {"wiki.html", "chamado.eml", "erros.xlsx"} <= sources

    top = base.search("erro 809 porta UDP")[0]
    assert top.chunk.source == "wiki.html"

    mail = base.search("impressora fiscal spooler")[0]
    assert mail.chunk.source == "chamado.eml"
    assert "Impressora fiscal travada" in mail.chunk.text  # assunto entra no texto

    sheet = base.search("E-771 certificado vencido")[0]
    assert sheet.chunk.source == "erros.xlsx"
    assert "Código: E-771" in sheet.chunk.text and "Significado: Certificado" in sheet.chunk.text
    assert sheet.citation() == "erros.xlsx (aba 1)"


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])  # manter referência viva
    app.setQuitOnLastWindowClosed(False)
    return app


# ---------------------------- pasta da equipe ------------------------------ #
@pytest.fixture
def team(workdir):
    team = workdir / "rede" / "suporte"
    (team / "consultas").mkdir(parents=True)
    (team / "modelos").mkdir(parents=True)
    (team / "consultas" / "sessoes_equipe.sql").write_text(
        "-- Sessões ativas (equipe)\nSELECT pid FROM pg_stat_activity", encoding="utf-8")
    (team / "consultas" / "duplicada.sql").write_text(
        "-- Versão da equipe\nSELECT 1", encoding="utf-8")
    (team / "modelos" / "boas_vindas.md").write_text(
        "# Boas-vindas (equipe)\nOlá {cliente}!", encoding="utf-8")
    local = workdir / "data" / "consultas"
    local.mkdir(parents=True, exist_ok=True)
    (local / "duplicada.sql").write_text("-- Versão local\nSELECT 2", encoding="utf-8")
    return team


def test_team_queries_are_merged_and_local_wins(team, workdir):
    queries = saved.load_saved_queries(workdir / "data" / "consultas", team / "consultas")
    assert queries["sessoes_equipe"].origin == "equipe"
    assert queries["duplicada"].origin == "local"
    assert queries["duplicada"].description == "Versão local"
    catalog = saved.format_catalog(queries)
    assert "`sessoes_equipe` 👥" in catalog and "compartilhada pela equipe" in catalog
    assert "`duplicada` 👥" not in catalog


def test_team_templates_are_merged(team, workdir):
    found = templates.load_templates(workdir / "data" / "modelos", team / "modelos")
    assert found["boas_vindas"].origin == "equipe"
    assert "`boas_vindas` 👥" in templates.catalog(found)


def test_missing_team_folder_is_ignored(workdir):
    missing = workdir / "nao_existe"
    assert saved.load_saved_queries(workdir / "data" / "consultas", missing) == {}
    assert templates.load_templates(workdir / "data" / "modelos", missing) == {}


def test_agent_commands_use_the_team_folder(team, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False, team_folder=str(team)))
    assert "sessoes_equipe" in agent.invoke("/consultas")
    assert "boas_vindas" in agent.invoke("/modelos")
    assert "Olá Ana!" in agent.invoke("/modelo boas_vindas cliente=Ana")

    agent_no_team = agent_mod.build_agent(AppSettings(save_history=False))
    assert "sessoes_equipe" not in agent_no_team.invoke("/consultas")


# --------------------------- ícone com status ------------------------------ #
def test_tray_icon_follows_online_status(app):
    from gui import tray_app

    icons, tips = [], []

    class FakeTray:
        def setIcon(self, icon):
            icons.append(icon)

        def setToolTip(self, text):
            tips.append(text)

    class FakeHotkey:
        combination = ""

    stub = type("Stub", (), {})()
    stub.tray, stub.hotkey, stub._online, stub._status_text = FakeTray(), FakeHotkey(), None, ""
    stub._update_tooltip = lambda: tray_app.TrayApp._update_tooltip(stub)

    tray_app.TrayApp._on_online_changed(stub, True, "IA online")
    tray_app.TrayApp._on_online_changed(stub, True, "IA online (gpt-4.1-mini)")
    assert len(icons) == 1  # mesmo status: não redesenha o ícone
    tray_app.TrayApp._on_online_changed(stub, False, "Modo offline: sem crédito")
    assert len(icons) == 2 and stub._online is False
    assert "Modo offline: sem crédito" in tips[-1]


def test_chat_window_emits_online_changed(app):
    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    window = ChatWindow(EchoAgent())
    try:
        seen = []
        window.online_changed.connect(lambda online, text: seen.append((online, text)))
        window._on_status_changed("Modo offline", False)
        assert seen == [(False, "Modo offline")]
    finally:
        window.shutdown()
        window.deleteLater()


def test_settings_dialog_keeps_team_folder(app, workdir):
    from gui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(AppSettings(team_folder=r"\\servidor\suporte"))
    assert dialog.team_folder.text() == r"\\servidor\suporte"
    dialog.team_folder.setText("  /mnt/equipe  ")
    assert dialog.result_settings().team_folder == "/mnt/equipe"
    dialog.deleteLater()


def test_team_dir_is_none_when_not_configured():
    agent = agent_mod.HybridAgent.__new__(agent_mod.HybridAgent)
    agent.settings = AppSettings(team_folder="  ")
    assert agent._team_dir("consultas") is None
    agent.settings = AppSettings(team_folder="/x")
    assert agent._team_dir("modelos") == Path("/x") / "modelos"
