"""Base de conhecimento da equipe, notas por cliente e Não perturbe."""
from datetime import datetime, timedelta

import pytest
from langchain_core.messages import AIMessage

import core.agent as agent_mod
from core import notes
from core.config import AppSettings
from rag.ingestion import TEAM_PREFIX, ingest, load_chunks, resolve_source
from rag.retrieval import KnowledgeBase, display_source
from tests.fake_llm import ScriptedChatModel

NOW = datetime(2026, 10, 1, 14, 0)


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


# --------------------------- base da equipe -------------------------------- #
@pytest.fixture
def team_base(workdir):
    base = workdir / "rede" / "suporte" / "base"
    (base / "procedimentos").mkdir(parents=True)
    (base / "procedimentos" / "certificado.md").write_text(
        "# Troca de certificado digital\n\nPara o erro E-900 do certificado A1 vencido, "
        "importe o novo arquivo .pfx em Configurações > Certificados.", encoding="utf-8")
    return base


def test_team_base_is_indexed_with_prefix(workdir, team_base):
    kb = workdir / "data" / "knowledge_base"
    report = ingest(kb, team_dir=team_base)
    sources = {c.source for c in load_chunks()}
    assert f"{TEAM_PREFIX}procedimentos/certificado.md" in sources
    assert "manual_login.md" in sources  # base local continua
    assert report.team_files == 1 and "Da base da equipe: **1**" in report.summary()

    base = KnowledgeBase(str(kb), team_dir=str(team_base))
    top = base.search("erro E-900 certificado vencido")[0]
    assert top.chunk.source.startswith(TEAM_PREFIX)
    assert top.citation() == "👥 procedimentos/certificado.md"


def test_unavailable_team_base_keeps_last_copy(workdir, team_base):
    kb = workdir / "data" / "knowledge_base"
    ingest(kb, team_dir=team_base)
    report = ingest(kb, team_dir=workdir / "rede_fora_do_ar")
    assert report.team_unavailable and "inacessível" in report.summary()
    assert any(c.source.startswith(TEAM_PREFIX) for c in load_chunks())
    assert report.files_removed == 0

    ingest(kb)  # pasta da equipe desconfigurada: os trechos dela saem do índice
    assert not any(c.source.startswith(TEAM_PREFIX) for c in load_chunks())


def test_resolve_and_display_source(tmp_path):
    assert resolve_source("a/b.md", tmp_path / "kb", tmp_path / "t") == tmp_path / "kb" / "a/b.md"
    assert resolve_source("equipe:x.md", tmp_path / "kb", tmp_path / "t") == tmp_path / "t" / "x.md"
    assert display_source("equipe:x.md") == "👥 x.md" and display_source("x.md") == "x.md"


def test_agent_uses_team_base_and_links(team_base, no_openai_key):
    team = team_base.parent
    agent = agent_mod.build_agent(AppSettings(save_history=False, team_folder=str(team)))
    reply = agent.invoke("/buscar certificado E-900")
    assert "👥 procedimentos/certificado.md" in reply
    assert (team_base / "procedimentos" / "certificado.md").resolve().as_uri() in reply
    sources = agent.invoke("/fontes")
    assert "👥 procedimentos/certificado.md" in sources


def test_tray_signature_includes_team_base(workdir, team_base):
    from gui import tray_app

    stub = type("Stub", (), {})()
    stub.settings = AppSettings(knowledge_base_dir=str(workdir / "data" / "knowledge_base"),
                                team_folder=str(team_base.parent))
    before = tray_app.TrayApp._kb_folders_signature(stub)
    (team_base / "novo.md").write_text("conteúdo novo da equipe", encoding="utf-8")
    assert tray_app.TrayApp._kb_folders_signature(stub) != before


# ---------------------------- notas por cliente ------------------------------ #
def test_add_and_read_notes(tmp_path):
    assert "Uso:" in notes.add_note("Padaria Silva sem separador", tmp_path)
    assert "Uso:" in notes.add_note("Padaria Silva |   ", tmp_path)
    assert "inválido" in notes.add_note("--- | texto", tmp_path)
    reply = notes.add_note(" Padaria  Silva | trocou o certificado ", tmp_path, now=NOW)
    assert "Nota registrada para **Padaria Silva**" in reply
    notes.add_note("padaria silva | usa Windows 7", tmp_path, now=NOW + timedelta(days=1))
    assert (tmp_path / "padaria_silva.md").read_text(encoding="utf-8").startswith(
        "# Padaria Silva\n\n- **01/10/2026 14:00** — trocou o certificado\n")
    title, entries = notes.load_notes("PADARIA SILVA", tmp_path)
    assert title == "Padaria Silva" and [t for _, t in entries] == [
        "trocou o certificado", "usa Windows 7"]
    text = notes.notes_text("Padaria Silva", tmp_path)
    assert text.index("usa Windows 7") < text.index("trocou o certificado")  # recentes primeiro
    assert notes.notes_text("Outro", tmp_path) == ""


def test_hand_edited_notes_and_catalog(tmp_path):
    (tmp_path / "mercado_bom.md").write_text(
        "# Mercado Bom\n\n- **01/09/2026 10:00** — servidor antigo\n  continua com SQL 2008\n",
        encoding="utf-8")
    notes.add_note("Ana & Cia | contrato premium", tmp_path, now=NOW)
    _, entries = notes.load_notes("Mercado Bom", tmp_path)
    assert entries == [("01/09/2026 10:00", "servidor antigo continua com SQL 2008")]
    catalog = notes.clients_catalog(tmp_path)
    assert catalog.index("Ana & Cia") < catalog.index("Mercado Bom")
    assert "| Mercado Bom | 1 | 01/09/2026 10:00 |" in catalog
    assert "Nenhum cliente" in notes.clients_catalog(tmp_path / "vazio")


def test_client_commands(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings())  # com histórico
    agent.invoke("a Padaria Silva está com erro 1045")
    agent.reset()
    assert "Nota registrada" in agent.invoke("/nota Padaria Silva | liberar porta 5432")
    report = agent.invoke("/cliente padaria silva")
    assert "liberar porta 5432" in report
    assert "Conversas que mencionam" in report  # conversa anterior aparece
    assert "Padaria Silva" in agent.invoke("/cliente")
    assert "Nenhuma nota para **Outro**" in agent.invoke("/cliente Outro")


def test_llm_reads_client_notes_masked(workdir, monkeypatch):
    import langchain_openai

    notes.add_note("Padaria Silva | contato: joao@padaria.com.br, CPF 529.982.247-25")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    model = ScriptedChatModel(script=[
        AIMessage("", tool_calls=[{"name": "consultar_cliente", "id": "c1",
                                   "args": {"nome": "Padaria Silva"}}]),
        AIMessage("Veja as notas."),
    ])
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: model)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert agent.invoke("o que sabemos da Padaria Silva?") == "Veja as notas."
    tool_result = model.seen[1][-1].content
    assert "Padaria Silva" in tool_result
    assert "529.982.247-25" not in tool_result and "joao@padaria.com.br" not in tool_result


# ------------------------------- Não perturbe -------------------------------- #
def _tray_stub():
    from gui import tray_app

    shown = []
    stub = type("Stub", (), {})()
    stub.tray = type("T", (), {"isVisible": lambda self: True,
                               "showMessage": lambda self, title, text, *a: shown.append(text)})()
    stub._dnd_until, stub._dnd_missed = None, 0
    stub._phone_held, stub.to_phone = 0, lambda event, text: None  # 0.83: celular (test_v083)
    stub.dnd_menu = type("M", (), {"setTitle": lambda self, t: shown.append(("title", t))})()
    stub.dnd_off_action = type("A", (), {"setEnabled": lambda self, v: None})()
    stub._update_tooltip = lambda: None
    stub.set_do_not_disturb = lambda until: tray_app.TrayApp.set_do_not_disturb(stub, until)
    stub.do_not_disturb = lambda: tray_app.TrayApp.do_not_disturb(stub)
    return tray_app, stub, shown


def test_do_not_disturb_holds_alerts(app):
    tray_app, stub, shown = _tray_stub()
    stub.set_do_not_disturb(datetime.now() + timedelta(hours=1))
    assert stub.do_not_disturb() and ("title", shown[-1][1]) == shown[-1]
    assert "Não perturbe (até" in shown[-1][1]
    tray_app.TrayApp._on_monitor_alert(stub, "🔔 **Monitor `x`:** 1 linha(s)")
    tray_app.TrayApp._on_monitor_alert(stub, "🔔 **Monitor `y`:** 1 linha(s)")
    assert stub._dnd_missed == 2 and not any(isinstance(s, str) for s in shown)

    stub.set_do_not_disturb(None)
    assert not stub.do_not_disturb() and stub._dnd_missed == 0
    assert "2 aviso(s) esperando no chat" in shown[-2]


def test_do_not_disturb_expires_by_itself(app):
    _, stub, shown = _tray_stub()
    stub._dnd_until = datetime.now() - timedelta(seconds=1)
    stub._dnd_missed = 1
    assert stub.do_not_disturb() is False
    assert stub._dnd_until is None and any("1 aviso(s)" in str(s) for s in shown)


def test_do_not_disturb_menu_and_tooltip(app):
    from gui import tray_app

    tips = []
    stub = type("Stub", (), {})()
    stub._status_text, stub._dnd_until = "IA online", datetime(2026, 10, 1, 15, 30)
    stub.hotkey = stub.clip_hotkey = type("H", (), {"combination": None})()
    stub.tray = type("T", (), {"setToolTip": lambda self, t: tips.append(t)})()
    tray_app.TrayApp._update_tooltip(stub)
    assert "🔕 Não perturbe até 15:30" in tips[-1]
