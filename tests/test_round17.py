"""Análise de logs, roteiros de diagnóstico e localizar na conversa (Ctrl+F)."""
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

import core.agent as agent_mod
from core import logs
from core.config import AppSettings
from tests.fake_llm import ScriptedChatModel

LOG_TEXT = """\
2026-10-01 08:00:01 INFO Serviço iniciado
2026-10-01 08:00:05 WARN Memória acima de 80%
2026-10-01 08:01:10 ERROR Conexão recusada ao banco 10.0.0.5:5432 (tentativa 1)
2026-10-01 08:01:40 ERROR Conexão recusada ao banco 10.0.0.5:5432 (tentativa 2)
2026-10-01 08:02:10 ERROR Conexão recusada ao banco 10.0.0.5:5432 (tentativa 3)
2026-10-01 08:03:00 ERROR ORA-12541: TNS:no listener
2026-10-01 08:04:00 INFO Usuário maria@cliente.com.br entrou
2026-10-01 08:05:00 FATAL Falha ao gravar nota fiscal 123456 (CPF 529.982.247-25)
"""


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


@pytest.fixture
def log_file(tmp_path):
    path = tmp_path / "servidor app.log"
    path.write_text(LOG_TEXT, encoding="utf-8")
    return path


# --------------------------------- logs ------------------------------------ #
def test_analyze_log_groups_errors(log_file):
    summary = logs.analyze_log(log_file)
    assert summary.lines == 8 and not summary.partial and summary.warnings == 1
    assert summary.errors[0][1] == 3 and "tentativa 3" in summary.errors[0][0]  # última ocorrência
    assert len(summary.errors) == 3
    assert summary.codes == ["ORA-12541"]
    md = summary.to_markdown()
    assert "Erros distintos: **3**" in md and "| 3 |" in md and "`ORA-12541`" in md
    assert "ÚLTIMAS LINHAS" in summary.for_llm()


def test_analyze_large_log_reads_only_the_tail(tmp_path):
    path = tmp_path / "grande.log"
    filler = "INFO linha comum de funcionamento normal do sistema\n" * 20000  # ~1 MB
    path.write_text("ERROR antigo que não deve aparecer\n" + filler + "ERROR erro recente\n",
                    encoding="utf-8")
    summary = logs.analyze_log(path)
    assert summary.partial and summary.lines < 20000
    assert [e for e, _ in summary.errors] == ["ERROR erro recente"]


def test_analyze_log_latin1_and_no_errors(tmp_path):
    path = tmp_path / "antigo.log"
    path.write_bytes("Aviso: sessão encerrada\nINFO ok\n".encode("cp1252"))
    summary = logs.analyze_log(path)
    assert summary.errors == [] and summary.warnings == 1
    assert "sessão" in summary.tail[0]


def test_log_command_offline_searches_codes(workdir, no_openai_key, log_file):
    kb = workdir / "data" / "knowledge_base"
    (kb / "oracle.md").write_text("# ORA-12541\n\nO listener do Oracle está parado: execute "
                                  "lsnrctl start no servidor.", encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    reply = agent.invoke(f'/log "{log_file}"')
    assert "Erros distintos: **3**" in reply
    assert "Na base de conhecimento" in reply and "lsnrctl start" in reply
    assert "Uso:" in agent.invoke("/log")
    assert "não encontrado" in agent.invoke("/log C:/nao/existe.log")


def test_log_command_without_errors(workdir, no_openai_key, tmp_path):
    path = tmp_path / "limpo.log"
    path.write_text("INFO tudo certo\nINFO fim\n", encoding="utf-8")
    reply = agent_mod.build_agent(AppSettings(save_history=False)).invoke(f"/log {path}")
    assert "Nenhuma linha de erro" in reply and "INFO fim" in reply


def test_log_command_with_llm_masks_personal_data(workdir, monkeypatch, log_file):
    import langchain_openai

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    model = ScriptedChatModel(script=[AIMessage("O listener do Oracle está parado.")])
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: model)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    reply = agent.invoke(f'/log "{log_file}"')
    assert reply.endswith("O listener do Oracle está parado.") and "Erros distintos" in reply
    sent = model.seen[0][-1].content
    assert "Analise o resumo deste arquivo de log" in sent and "ORA-12541" in sent
    assert "529.982.247-25" not in sent and "maria@cliente.com.br" not in sent


# -------------------------------- roteiros --------------------------------- #
def test_playbooks_listed_and_shown(workdir, no_openai_key):
    folder = workdir / "data" / "roteiros"
    folder.mkdir(parents=True)
    (folder / "lentidao.md").write_text("# Sistema lento\n\n1. Rode `/rodar bloqueios`.",
                                        encoding="utf-8")
    team = workdir / "rede"
    (team / "roteiros").mkdir(parents=True)
    (team / "roteiros" / "impressora.md").write_text("# Impressora fiscal\n\n1. Reinicie.",
                                                     encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings(save_history=False, team_folder=str(team)))
    listing = agent.invoke("/roteiros")
    assert "`lentidao` | Sistema lento" in listing and "`impressora` 👥" in listing
    shown = agent.invoke("/roteiro lentidao")
    assert shown.startswith("## Sistema lento") and "/rodar bloqueios" in shown
    assert "não existe" in agent.invoke("/roteiro xyz")


def test_no_playbooks(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "Nenhum roteiro" in agent.invoke("/roteiros")


def test_shipped_playbooks_reference_real_queries():
    root = Path(__file__).resolve().parents[1]
    queries = {p.stem for p in (root / "data" / "consultas").glob("*.sql")}
    playbooks = list((root / "data" / "roteiros").glob("*.md"))
    assert len(playbooks) >= 2
    import re

    for path in playbooks:
        text = path.read_text(encoding="utf-8")
        assert text.startswith("# ")
        for name in re.findall(r"/rodar (\w+)", text):
            assert name in queries, f"{path.name} cita consulta inexistente: {name}"


def test_llm_can_use_playbook(workdir, monkeypatch):
    import langchain_openai

    folder = workdir / "data" / "roteiros"
    folder.mkdir(parents=True)
    (folder / "vpn.md").write_text("# VPN caiu\n\n1. Verifique a porta UDP 500.", encoding="utf-8")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    model = ScriptedChatModel(script=[
        AIMessage("", tool_calls=[{"name": "usar_roteiro", "id": "c1", "args": {"nome": "vpn"}}]),
        AIMessage("Passo 1: verifique a porta UDP 500."),
    ])
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: model)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "UDP 500" in agent.invoke("a VPN caiu, o que faço?")
    assert "Verifique a porta UDP 500" in model.seen[1][-1].content


# ------------------------------- GUI: logs --------------------------------- #
def test_dropped_log_is_analyzed_not_imported(app, log_file, tmp_path):
    from PyQt6.QtCore import QMimeData, QPointF, Qt, QUrl
    from PyQt6.QtGui import QDropEvent

    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    window = ChatWindow(EchoAgent())
    try:
        sent, imported = [], []
        window._request.disconnect()
        window._request.connect(lambda text, images: sent.append(text))
        window.files_dropped.connect(imported.append)
        doc = tmp_path / "manual.md"
        doc.write_text("# Manual", encoding="utf-8")
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(log_file)), QUrl.fromLocalFile(str(doc))])
        event = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime,
                           Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        window.dropEvent(event)
        app.processEvents()
        assert sent == [f'/log "{log_file}"']
        assert len(imported) == 1 and [Path(p) for p in imported[0]] == [doc]
        assert "servidor app.log" in window._bubbles[-1].raw_text
        window._set_busy(False)
    finally:
        window.shutdown()
        window.deleteLater()


def test_tray_pick_log_file(app, monkeypatch):
    from gui import tray_app

    calls = []
    stub = type("Stub", (), {})()
    stub.chat = type("C", (), {"isVisible": lambda self: False,
                               "analyze_log": lambda self, p: calls.append(p)})()
    monkeypatch.setattr(tray_app.QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: ("/tmp/app.log", "")))
    tray_app.TrayApp.pick_log_file(stub)
    monkeypatch.setattr(tray_app.QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: ("", "")))
    tray_app.TrayApp.pick_log_file(stub)
    assert calls == ["/tmp/app.log"]


# ------------------------------ Ctrl+F -------------------------------------- #
def test_find_in_conversation(app):
    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    window = ChatWindow(EchoAgent())
    try:
        window.add_message("Sessão travada no servidor", "user")
        window.add_message("A sessão 123 foi encerrada", "bot")
        window.add_message("Outra coisa", "user")
        window.open_find()
        assert window.find_bar.isVisibleTo(window)
        window.find_input.setText("SESSAO")  # sem acento e maiúsculas
        assert window.find_count.text() == "2 de 2"  # começa pela mais recente
        assert window._found.raw_text == "A sessão 123 foi encerrada"
        assert window._found.label.property("found") is True
        window.find_next()
        assert window.find_count.text() == "1 de 2" and "travada" in window._found.raw_text
        window.find_next(backwards=True)
        assert window.find_count.text() == "2 de 2"
        window.find_input.setText("inexistente")
        assert window.find_count.text() == "0 de 0" and window._found is None
        window.find_input.setText("travada")
        found = window._found
        window.close_find()
        assert not window.find_bar.isVisibleTo(window) and found.label.property("found") is False
        window.find_input.setText("")
        window.clear_conversation()  # não quebra com mensagens apagadas
        assert window._found is None
    finally:
        window.shutdown()
        window.deleteLater()
