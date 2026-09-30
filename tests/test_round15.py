"""Reescrever para o cliente, painel /hoje e backup dos dados."""
import json
import zipfile
from datetime import datetime, timedelta

import pytest
from langchain_core.messages import AIMessage

import core.agent as agent_mod
from core import backup, monitors, reminders, report
from core.config import AppSettings
from tests.fake_llm import ScriptedChatModel

NOW = datetime(2026, 10, 1, 14, 0)


@pytest.fixture
def app():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


def use_script(monkeypatch, *messages):
    import langchain_openai

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    model = ScriptedChatModel(script=list(messages))
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: model)
    return model


# ------------------------- reescrever para o cliente ------------------------ #
def test_rewrite_for_client_uses_llm_with_masking(workdir, monkeypatch):
    model = use_script(monkeypatch, AIMessage("Olá! Seu acesso foi liberado."))
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    reply = agent.invoke("/para-cliente conta bloqueada (CPF 529.982.247-25); "
                         "UPDATE usuarios SET bloqueado=false")
    assert "**Texto para o cliente**" in reply and "Seu acesso foi liberado" in reply
    assert "mascarados" in reply
    system, human = model.seen[0]
    assert "CLIENTE final" in system.content
    assert "529.982.247-25" not in human.content and "[CPF]" in human.content


def test_rewrite_without_personal_data_has_no_mask_note(workdir, monkeypatch):
    use_script(monkeypatch, AIMessage("Pronto, resolvido."))
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    reply = agent.invoke("/para-cliente reiniciamos o serviço do spooler")
    assert "Pronto, resolvido." in reply and "mascarados" not in reply


def test_rewrite_offline_and_usage(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "Uso:" in agent.invoke("/para-cliente")
    reply = agent.invoke("/para-cliente texto técnico")
    assert "precisa da IA" in reply and "/modelos" in reply


def test_rewrite_llm_failure_falls_back(workdir, monkeypatch):
    from tests.conftest import openai_quota_error

    model = use_script(monkeypatch)
    model.script = [openai_quota_error()]
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    reply = agent.invoke("/para-cliente reiniciamos o serviço")
    assert "IA indisponível" in reply and not agent.llm_available


def test_bot_bubbles_offer_rewrite(app):
    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent, wait_until

    window = ChatWindow(EchoAgent())
    try:
        sent = []
        window._request.disconnect()
        window._request.connect(lambda text, images: sent.append(text))
        bubble = window.add_message("Execute o reparo do banco.", "bot")
        bubble.rewrite_requested.emit()
        assert wait_until(app, lambda: sent)
        assert sent == ["/para-cliente Execute o reparo do banco."]
        assert window._bubbles[-1].raw_text == "✉ Reescrever a resposta para o cliente"
        assert window._busy
        window.run_command("/hoje", "x")  # ocupado: não empilha outro pedido
        assert len(sent) == 1 and "Aguarde" in window._bubbles[-1].raw_text
        window._set_busy(False)
    finally:
        window.shutdown()
        window.deleteLater()


# ---------------------------------- /hoje ----------------------------------- #
def test_today_report(tmp_path):
    hist = tmp_path / "conversas"
    hist.mkdir()
    (hist / "2026-10-01_090000.md").write_text(
        "# x\n\n### Usuário — 01/10/2026 09:00:00\n\nerro 1045\n\n"
        "### Usuário — 01/10/2026 09:01:00\n\n/sql SELECT 1\n\n", encoding="utf-8")
    (hist / "2026-09-30_090000.md").write_text("# ontem", encoding="utf-8")
    fb = tmp_path / "fb.jsonl"
    fb.write_text(json.dumps({"quando": "2026-10-01T10:00:00", "avaliacao": "positiva"}),
                  encoding="utf-8")
    rem = reminders.ReminderStore(tmp_path / "r.json")
    rem.add(NOW - timedelta(minutes=5), "ligar para a Maria")
    rem.add(NOW + timedelta(hours=2), "conferir backup")
    rem.add(NOW + timedelta(days=2), "renovar certificado")
    mon = monitors.MonitorStore(tmp_path / "m.json")
    mon.upsert(monitors.Monitor("bloqueios", 5, last_run=NOW.isoformat(), last_rows=3))
    mon.upsert(monitors.Monitor("lentas", 10))

    text = report.today_report(NOW, hist, fb, rem, mon)
    assert "## Hoje, 01/10/2026" in text
    assert "1 conversa(s), 1 pergunta(s)" in text and "👍 1 · 👎 0" in text
    assert "13:55 — ligar para a Maria *(atrasado)*" in text
    assert "16:00 — conferir backup" in text and "renovar" not in text
    assert "e mais 1 para os próximos dias" in text
    assert "`bloqueios` (a cada 5 min): 🔴 3 linha(s)" in text
    assert "`lentas` (a cada 10 min): aguardando" in text


def test_today_report_empty(tmp_path):
    text = report.today_report(NOW, tmp_path / "nada", tmp_path / "fb.jsonl")
    assert "0 conversa(s)" in text and "nenhuma ainda" in text
    assert "- nenhum" in text and "nenhum ativo" in text


def test_today_command(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings())
    agent.reminders.add(datetime.now(), "retornar ao cliente")  # hoje, mesmo perto da meia-noite
    text = agent.invoke("/hoje")
    assert "Hoje," in text and "retornar ao cliente" in text


# ---------------------------------- backup ---------------------------------- #
def test_backup_contents(workdir, tmp_path):
    data = workdir / "data"
    (data / "notas").mkdir(parents=True)
    (data / "notas" / "padaria.md").write_text("# Padaria", encoding="utf-8")
    (data / "index").mkdir()
    (data / "index" / "chunks.json").write_text("[]", encoding="utf-8")
    (data / "exportacoes").mkdir()
    (data / "exportacoes" / "x.csv").write_text("a", encoding="utf-8")
    (data / "lembretes.tmp").write_text("x", encoding="utf-8")
    (workdir / ".env").write_text("OPENAI_API_KEY=sk-segredo", encoding="utf-8")
    dest = tmp_path / "backups"

    path, count = backup.create_backup(dest, AppSettings(team_folder="/equipe"), now=NOW)
    assert path.name == "SupAux_backup_2026-10-01_1400.zip"
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        assert "data/notas/padaria.md" in names
        assert "data/knowledge_base/manual_login.md" in names
        assert "configuracoes.json" in names and "LEIA-ME.txt" in names
        assert not any("index/" in n or "exportacoes/" in n or n.endswith(".tmp") for n in names)
        assert not any(n.endswith(".env") for n in names)
        assert all(b"sk-segredo" not in zf.read(n) for n in names)
        cfg = json.loads(zf.read("configuracoes.json"))
        assert cfg["configuracoes"]["team_folder"] == "/equipe"
    assert count == len(names) - 1  # LEIA-ME não conta
    again, _ = backup.create_backup(dest, AppSettings(), now=NOW)
    assert again.name.endswith("_2.zip")
    assert not list(dest.glob("*.tmp"))


def test_backup_includes_knowledge_base_outside_data(workdir, tmp_path):
    kb = tmp_path / "manuais"
    (kb / "sub").mkdir(parents=True)
    (kb / "sub" / "guia.md").write_text("# Guia", encoding="utf-8")
    path, _ = backup.create_backup(tmp_path / "b", AppSettings(knowledge_base_dir=str(kb)), now=NOW)
    with zipfile.ZipFile(path) as zf:
        assert "base_de_conhecimento/sub/guia.md" in zf.namelist()


def test_backup_backups_inside_data_are_skipped(workdir):
    dest = workdir / "data" / "backups"
    backup.create_backup(dest, AppSettings(), now=NOW)
    second, _ = backup.create_backup(dest, AppSettings(), now=NOW + timedelta(minutes=1))
    with zipfile.ZipFile(second) as zf:
        assert not any("SupAux_backup_" in n for n in zf.namelist())


def test_tray_backup_flow(app, workdir, tmp_path, monkeypatch):
    from gui import tray_app
    from tests.test_gui import wait_until

    messages = []

    class FakeChat:
        def isVisible(self):
            return False

        def add_message(self, text, role):
            messages.append((role, text))

        def show_and_raise(self):
            pass

    from PyQt6.QtCore import QObject

    owner = QObject()
    stub = type("Stub", (QObject,), {})()
    stub.chat = FakeChat()
    monkeypatch.setattr(tray_app.QFileDialog, "getExistingDirectory",
                        staticmethod(lambda *a, **k: str(tmp_path / "destino")))
    tray_app.TrayApp.make_backup(stub)
    assert wait_until(app, lambda: messages, timeout_ms=5000)
    role, text = messages[0]
    assert role == "bot" and "Backup criado" in text and ".env" in text
    assert list((tmp_path / "destino").glob("SupAux_backup_*.zip"))

    monkeypatch.setattr(tray_app.QFileDialog, "getExistingDirectory",
                        staticmethod(lambda *a, **k: ""))  # cancelou
    tray_app.TrayApp.make_backup(stub)
    app.processEvents()
    assert len(messages) == 1
    owner.deleteLater()
