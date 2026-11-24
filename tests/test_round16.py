"""Glossário de sinônimos, perguntas frequentes e janela fixa no topo."""
import json
from datetime import datetime

import pytest

import core.agent as agent_mod
from core import report
from core.config import PERSONAL_FIELDS, AppSettings
from rag import glossary
from rag.retrieval import KnowledgeBase, tokenize

NOW = datetime(2026, 10, 20, 10, 0)


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


# -------------------------------- glossário -------------------------------- #
def test_parse_line():
    assert glossary.parse_line("NF = Nota Fiscal = NFe") == [["nf"], ["nota", "fiscal"], ["nfe"]]
    assert glossary.parse_line("# comentário = x") == []
    assert glossary.parse_line("sem igual") == []
    assert glossary.parse_line("nf = ") == []  # um termo só não é grupo


def test_expand_adds_synonyms(tmp_path):
    path = tmp_path / "g.txt"
    path.write_text("nf = nota fiscal\nbd = banco de dados\n", encoding="utf-8")
    g = glossary.Glossary([path, tmp_path / "nao_existe.txt"])
    assert g.expand(tokenize("erro na NF")) == ["erro", "nf", "nota", "fiscal"]
    assert g.expand(tokenize("nota fiscal rejeitada")) == ["nota", "fiscal", "rejeitada", "nf"]
    assert g.expand(tokenize("nota de débito")) == ["nota", "debito"]  # termo incompleto
    path.write_text("nf = nota fiscal\nsenha = password\n", encoding="utf-8")
    assert "password" in g.expand(tokenize("trocar senha"))  # relido quando muda


def test_search_finds_document_through_synonym(workdir):
    kb = workdir / "data" / "knowledge_base"
    (kb / "fiscal.md").write_text(
        "# Rejeição 539\n\nA nota fiscal foi rejeitada por duplicidade: consulte a chave "
        "de acesso na SEFAZ antes de reenviar.", encoding="utf-8")
    path = workdir / "g.txt"
    path.write_text("nf = nota fiscal\n", encoding="utf-8")
    plain = KnowledgeBase(str(kb))
    assert plain.search("NF duplicada") == []  # ninguém escreve "NF" nos documentos
    with_glossary = KnowledgeBase(str(kb), glossary=glossary.Glossary([path]))
    found = {r.chunk.source for r in with_glossary.search("NF duplicada", k=2)}
    assert found == {"fiscal.md", "notas_versao.txt"}  # ambos falam em "nota fiscal"


def test_example_created_once_and_add_group(tmp_path):
    path = tmp_path / "data" / "glossario.txt"
    glossary.ensure_example(path)
    assert "nf = nota fiscal" in path.read_text(encoding="utf-8")
    path.write_text("# meu\n", encoding="utf-8")
    glossary.ensure_example(path)  # nunca sobrescreve
    assert path.read_text(encoding="utf-8") == "# meu\n"
    assert "Uso:" in glossary.add_group("sem sinal", path)
    assert "adicionados" in glossary.add_group(" os =  ordem de serviço ", path)
    assert path.read_text(encoding="utf-8").endswith("os = ordem de serviço\n")


def test_glossary_commands_and_team_file(workdir, no_openai_key):
    team = workdir / "rede"
    team.mkdir()
    (team / "glossario.txt").write_text("pdv = frente de caixa\n", encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings(save_history=False, team_folder=str(team)))
    assert (workdir / "data" / "glossario.txt").exists()  # exemplo criado
    text = agent.invoke("/glossario")
    assert "nf = nota fiscal" in text and "pdv = frente caixa" in text
    assert "adicionados" in agent.invoke("/sinonimo tef = cartão")
    assert "tef = cartao" in agent.invoke("/glossario")


def test_empty_glossary_catalog(tmp_path):
    text = glossary.catalog(glossary.Glossary([tmp_path / "x.txt"]))
    assert "Glossário vazio" in text


# ---------------------------- perguntas frequentes -------------------------- #
def _conversation(path, *questions):
    path.write_text("# x\n\n" + "".join(
        f"### Usuário — 01/10/2026 10:00:00\n\n{q}\n\n### SupAux — 01/10/2026 10:00:01\n\nok\n\n"
        for q in questions), encoding="utf-8")


def test_frequent_questions(tmp_path):
    hist = tmp_path / "conversas"
    hist.mkdir()
    _conversation(hist / "2026-10-10_090000.md", "Como liberar o usuário bloqueado?",
                  "/sql SELECT 1", "erro 1045 ao entrar")
    _conversation(hist / "2026-10-12_090000.md", "como liberar usuário bloqueado no sistema",
                  "impressora fiscal travou")
    _conversation(hist / "2026-10-15_090000.md", "liberar usuario bloqueado", "Erro 1045 ao entrar!")
    _conversation(hist / "2026-08-01_090000.md", "impressora fiscal travou")  # fora do período
    fb = tmp_path / "fb.jsonl"
    fb.write_text(json.dumps({"avaliacao": "negativa", "pergunta": "erro 1045 ao entrar"}),
                  encoding="utf-8")

    text = report.frequent_questions(hist, NOW, feedback_file=fb)
    assert "(6 analisada(s))" in text
    rows = [line for line in text.splitlines()
            if line.startswith("| ") and "Vezes" not in line and "---" not in line]
    assert rows[0].startswith("| 1 | 3 | Como liberar o usuário bloqueado?")
    assert rows[1].startswith("| 2 | 2 | erro 1045 ao entrar") and rows[1].endswith("| sim |")
    assert "impressora" not in text  # só uma vez no período


def test_frequent_questions_empty(tmp_path):
    text = report.frequent_questions(tmp_path / "nada", NOW)
    assert "Nenhuma pergunta repetida" in text


def test_frequent_command(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings())
    agent.invoke("erro 1045 ao entrar no sistema")
    agent.reset()
    agent.invoke("erro 1045 ao entrar no sistema")
    assert "| 2 | erro 1045 ao entrar no sistema" in agent.invoke("/frequentes")


# ------------------------------ sempre no topo ------------------------------ #
def test_pin_button_toggles_on_top(app):
    from PyQt6.QtCore import Qt

    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    window = ChatWindow(EchoAgent())
    try:
        changes = []
        window.on_top_changed.connect(changes.append)
        window.show()
        window.pin_btn.click()
        assert window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
        assert window.isVisible() and changes == [True]
        window.set_on_top(False)  # vindo da configuração: não emite de novo
        assert not window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
        assert not window.pin_btn.isChecked() and changes == [True]
    finally:
        window.shutdown()
        window.deleteLater()


def test_on_top_is_personal_and_saved(app, monkeypatch):
    from gui import tray_app

    saved = {}

    class FakeSettings(AppSettings):
        def save(self):
            saved["on_top"] = self.chat_on_top

    monkeypatch.setattr(tray_app.AppSettings, "load", classmethod(lambda cls: FakeSettings()))
    stub = type("Stub", (), {})()
    stub.settings = AppSettings()
    tray_app.TrayApp._save_on_top(stub, True)
    assert saved == {"on_top": True} and stub.settings.chat_on_top is True
    assert "chat_on_top" in PERSONAL_FIELDS and "chat_on_top" in tray_app._UI_ONLY_FIELDS


def test_settings_dialog_keeps_on_top(app):
    from gui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(AppSettings(chat_on_top=True))
    assert dialog.result_settings().chat_on_top is True
    dialog.deleteLater()
