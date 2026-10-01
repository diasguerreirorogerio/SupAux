"""Relatar problema do SupAux e cliente reconhecido na pergunta."""
import json
import zipfile
from datetime import datetime

import pytest
from PyQt6.QtWidgets import QApplication

from core import completion, problem_report
from core.config import AppSettings

NOW = datetime(2026, 10, 1, 9, 30)


@pytest.fixture
def app():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


# ---------------------------- relatar problema ------------------------------ #
def test_scrub_removes_secrets_and_personal_data(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-segredo-muito-secreto")
    monkeypatch.setenv("PG_PASSWORD_PRODUCAO", "senhaForte123")
    monkeypatch.setenv("CURTO_KEY", "abc")  # curto demais: não vira falso positivo
    text = ("erro com sk-segredo-muito-secreto e senhaForte123; cliente CPF 529.982.247-25, "
            "maria@cliente.com.br; abc continua")
    clean = problem_report.scrub(text)
    assert "sk-segredo" not in clean and "senhaForte123" not in clean
    assert clean.count("[SEGREDO REMOVIDO]") == 2
    assert "529.982.247-25" not in clean and "maria@cliente.com.br" not in clean
    assert "abc continua" in clean


def test_problem_report_contents(workdir, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-segredo-muito-secreto")
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "supaux.log").write_text(
        "2026-10-01 ERROR falha com chave sk-segredo-muito-secreto\n"
        "2026-10-01 WARNING consulta do CPF 529.982.247-25\n", encoding="utf-8")
    (logs / "supaux.log.1").write_text("log anterior\n", encoding="utf-8")
    (workdir / ".env").write_text("OPENAI_API_KEY=sk-segredo-muito-secreto", encoding="utf-8")
    (workdir / "data" / "conversas").mkdir(parents=True)
    (workdir / "data" / "conversas" / "x.md").write_text("conversa privada", encoding="utf-8")

    path = problem_report.create_problem_report(
        tmp_path / "out", logs, AppSettings(team_folder="/equipe"),
        "o chat travou ao colar o CPF 529.982.247-25", NOW, env_report="[OK  ] Banco: Conectado")
    assert path.name == "SupAux_problema_2026-10-01_0930.zip"
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        assert names == {"LEIA-ME.txt", "ambiente.txt", "configuracoes.json",
                         "logs/supaux.log.txt", "logs/supaux.log.1.txt"}
        everything = b"".join(zf.read(n) for n in names).decode("utf-8")
        assert "sk-segredo" not in everything and "529.982.247-25" not in everything
        assert "conversa privada" not in everything
        assert "o chat travou ao colar o CPF [CPF]" in zf.read("LEIA-ME.txt").decode("utf-8")
        assert json.loads(zf.read("configuracoes.json"))["configuracoes"]["team_folder"] == "/equipe"
        assert "ERROR falha com chave [SEGREDO REMOVIDO]" in zf.read("logs/supaux.log.txt").decode()
    again = problem_report.create_problem_report(tmp_path / "out", logs, AppSettings(), "", NOW,
                                                 env_report="")
    assert again.name.endswith("_2.zip")


def test_problem_report_large_log_keeps_tail(tmp_path, monkeypatch):
    monkeypatch.setattr(problem_report, "MAX_LOG_BYTES", 100)
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "supaux.log").write_text("início antigo " * 50 + "FIM RECENTE", encoding="utf-8")
    path = problem_report.create_problem_report(tmp_path, logs, AppSettings(), "", NOW,
                                                env_report="")
    with zipfile.ZipFile(path) as zf:
        text = zf.read("logs/supaux.log.txt").decode("utf-8")
    assert text.endswith("FIM RECENTE") and len(text) <= 110


def test_environment_report(workdir, monkeypatch):
    from core import diagnostics

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(diagnostics, "check_postgres", lambda s: (False, "recusado"))
    text = problem_report.environment_report(AppSettings())
    assert text.startswith("SupAux ")
    assert "[AVISO] IA: sem chave OpenAI (.env)" in text
    assert "[FALHA] Banco (Padrão): recusado" in text
    assert "[AVISO] Arquivo .env: não encontrado" in text


def test_tray_report_flow(app, workdir, tmp_path, monkeypatch):
    from gui import tray_app
    from tests.test_gui import wait_until

    messages = []
    monkeypatch.setattr(tray_app.QInputDialog, "getMultiLineText",
                        staticmethod(lambda *a, **k: ("travou", True)))
    monkeypatch.setattr(tray_app.QFileDialog, "getExistingDirectory",
                        staticmethod(lambda *a, **k: str(tmp_path / "relatos")))
    monkeypatch.setattr(tray_app, "log_dir", lambda: tmp_path / "sem_logs")
    monkeypatch.setattr(problem_report, "environment_report", lambda s: "ambiente de teste")
    from PyQt6.QtCore import QObject

    stub = type("Stub", (QObject,), {})()
    stub.chat = type("C", (), {"isVisible": lambda self: False,
                               "add_message": lambda self, t, r: messages.append((r, t)),
                               "show_and_raise": lambda self: None})()
    tray_app.TrayApp.report_problem(stub)
    assert wait_until(app, lambda: messages, timeout_ms=5000)
    assert messages[0][0] == "bot" and "Relato gerado" in messages[0][1]
    assert list((tmp_path / "relatos").glob("SupAux_problema_*.zip"))

    monkeypatch.setattr(tray_app.QInputDialog, "getMultiLineText",
                        staticmethod(lambda *a, **k: ("", False)))  # cancelou
    tray_app.TrayApp.report_problem(stub)
    app.processEvents()
    assert len(messages) == 1


# --------------------------- cliente reconhecido ----------------------------- #
@pytest.fixture
def window(app):
    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    window = ChatWindow(EchoAgent())
    window._set_catalog(completion.Catalog(args={"/cliente": [
        ("Padaria Silva", "2 nota(s)"), ("Padaria Silva Filial", "1 nota(s)"),
        ("São João", "1 nota(s)"), ("TI", "1 nota(s)")]}))
    sent = []
    window._request.disconnect()
    window._request.connect(lambda text, images: sent.append(text))
    window.sent = sent
    yield window
    window.shutdown()
    window.deleteLater()


def test_clients_in(window):
    assert window._clients_in("a padaria silva não emite nota") == ["Padaria Silva"]
    assert window._clients_in("PADARIA SILVA FILIAL caiu") == ["Padaria Silva Filial",
                                                              "Padaria Silva"]
    assert window._clients_in("cliente sao joao ligou") == ["São João"]
    assert window._clients_in("padarias silvana") == []      # só palavra inteira
    assert window._clients_in("o TI do cliente") == []       # nomes curtos demais ignorados


def test_client_action_on_answer(window):
    from PyQt6.QtWidgets import QPushButton

    window._last_question = "a Padaria Silva está sem acesso"
    window._busy = True
    window._on_response("Verifique a conta.")
    buttons = {b.text(): b for b in window._bubbles[-1].findChildren(QPushButton, "QuickAction")}
    assert "📝 Notas: Padaria Silva" in buttons and "✉ Para o cliente" in buttons
    buttons["📝 Notas: Padaria Silva"].click()
    assert window.sent == ["/cliente Padaria Silva"]
    assert window._bubbles[-1].raw_text == "📝 Notas de Padaria Silva"
    window._set_busy(False)
