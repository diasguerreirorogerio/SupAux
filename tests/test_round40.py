"""Caixa de entrada da equipe: /passar, /lembrar-para e /recebidos."""
from datetime import datetime

import core.agent as agent_mod
from core import handoff
from core.config import AppSettings
from core.reminders import ReminderStore

NOW = datetime(2026, 10, 2, 10, 0)


def make_agent(workdir, user, monkeypatch):
    monkeypatch.setenv("SUPAUX_USUARIO", user)
    return agent_mod.build_agent(AppSettings(save_history=False,
                                             team_folder=str(workdir / "equipe")))


# --------------------------------- módulo ------------------------------------ #
def test_send_pending_and_mark_read(tmp_path):
    first = handoff.send(tmp_path, "ana", "Maria", handoff.KIND_ATTENDANCE, "resumo", now=NOW)
    second = handoff.send(tmp_path, "ana", "maria", handoff.KIND_REMINDER, "ligar",
                          due=datetime(2026, 10, 2, 15, 0), now=NOW)
    assert first != second and first.parent.name == "maria"  # mesmo segundo: nome novo
    items = handoff.pending(tmp_path, "maria")
    assert [(i.sender, i.kind) for i in items] == [("ana", "atendimento"), ("ana", "lembrete")]
    assert items[1].due_dt == datetime(2026, 10, 2, 15, 0) and items[0].due_dt is None
    assert handoff.pending(tmp_path, "joao") == [] and handoff.pending(None, "maria") == []
    handoff.mark_read(items[0])
    assert len(handoff.pending(tmp_path, "maria")) == 1
    assert (first.parent / "lidos" / first.name).exists()


def test_corrupt_files_are_ignored(tmp_path):
    folder = tmp_path / "caixa" / "maria"
    folder.mkdir(parents=True)
    (folder / "x.json").write_text("{quebrado", encoding="utf-8")
    (folder / "y.json").write_text('{"de": "ana"}', encoding="utf-8")
    assert handoff.pending(tmp_path, "maria") == []


def test_known_analysts_and_notice(tmp_path):
    (tmp_path / "auditoria").mkdir()
    (tmp_path / "auditoria" / "joao_pc1.jsonl").write_text("", encoding="utf-8")
    (tmp_path / "notas" / "cli").mkdir(parents=True)
    (tmp_path / "notas" / "cli" / "ana.md").write_text("# C\n", encoding="utf-8")
    handoff.send(tmp_path, "ana", "lia", "atendimento", "x", now=NOW)
    assert handoff.known_analysts(tmp_path) == {"joao", "ana", "lia"}
    assert handoff.notice([]) == ""
    items = handoff.pending(tmp_path, "lia")
    assert "1** item(ns) de colegas (ana)" in handoff.notice(items)


def test_inbox_report(tmp_path):
    assert "não está configurada" in handoff.inbox_report(None, "maria")
    assert "Nada novo" in handoff.inbox_report(tmp_path, "maria")
    handoff.send(tmp_path, "ana", "maria", "atendimento", "primeiro | caso", now=NOW)
    handoff.send(tmp_path, "joao", "maria", "lembrete", "segundo", now=datetime(2026, 10, 2, 11, 0),
                 due=datetime(2026, 10, 2, 15, 0))
    text = handoff.inbox_report(tmp_path, "maria")
    assert text.index("| 1 | joao") < text.index("| 2 | ana")  # recentes primeiro
    assert "primeiro ¦ caso" in text and "⏰ lembrete" in text
    assert "Não há o item nº 9" in handoff.inbox_report(tmp_path, "maria", "9")
    opened = handoff.inbox_report(tmp_path, "maria", "2")
    assert "de ana" in opened and "primeiro | caso" in opened and "marcado como lido" in opened
    assert len(handoff.pending(tmp_path, "maria")) == 1
    assert "1 item(ns) marcado(s)" in handoff.inbox_report(tmp_path, "maria", "limpar")
    assert "Nada novo" in handoff.inbox_report(tmp_path, "maria")


# --------------------------------- comandos ---------------------------------- #
def test_pass_attendance_end_to_end(workdir, no_openai_key, monkeypatch):
    ana = make_agent(workdir, "ana", monkeypatch)
    assert ana.invoke("/passar").startswith("Uso:")
    assert "para você mesmo" in ana.invoke("/passar ana oi")
    assert "Ainda não há atendimento" in ana.invoke("/passar maria")
    ana.invoke("cliente Padaria sem acesso ao portal, erro 539")
    reply = ana.invoke("/passar maria retornar até 17h")
    assert reply.startswith("📨 Atendimento enviado para **maria** (resumo e recado)")
    assert "Não encontrei `maria`" in reply

    maria = make_agent(workdir, "maria", monkeypatch)
    assert "1** item(ns) de colegas (ana)" in (maria.warmup() or "")
    listing = maria.invoke("/recebidos")
    assert "| 1 | ana |" in listing
    opened = maria.invoke("/recebidos 1")
    assert "**Recado:** retornar até 17h" in opened and "Padaria sem acesso" in opened
    assert "Nada novo" in maria.invoke("/recebidos")


def test_remind_colleague(workdir, no_openai_key, monkeypatch):
    ana = make_agent(workdir, "ana", monkeypatch)
    assert ana.invoke("/lembrar-para maria 15h").startswith("Uso:")
    assert ana.invoke("/lembrar-para maria zzz ligar").startswith("⚠")
    reply = ana.invoke("/lembrar-para maria 30m retornar ao cliente Silva")
    assert reply.startswith("⏰ Lembrete enviado para **maria**")
    (item,) = handoff.pending(workdir / "equipe", "maria")
    assert item.kind == "lembrete" and item.text == "retornar ao cliente Silva (de ana)"
    assert item.due_dt is not None


def test_commands_without_team_folder(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    for cmd in ("/passar maria oi", "/lembrar-para maria 1h x", "/recebidos"):
        assert "pasta da equipe" in agent.invoke(cmd)
    names = [c[0] for c in agent.completion_catalog().commands]
    assert {"/passar", "/lembrar-para", "/recebidos"} <= set(names)


# ----------------------------------- bandeja --------------------------------- #
def test_tray_imports_reminders_and_notifies(workdir, monkeypatch):
    from gui import tray_app

    monkeypatch.setenv("SUPAUX_USUARIO", "maria")
    folder = workdir / "equipe"
    handoff.send(folder, "ana", "maria", "lembrete", "ligar (de ana)",
                 due=datetime(2026, 10, 3, 15, 0), now=NOW)
    handoff.send(folder, "ana", "maria", "atendimento", "resumo", now=NOW)
    messages, notes = [], []
    stub = type("Stub", (), {})()
    stub.settings = AppSettings(team_folder=str(folder))
    stub.reminders = ReminderStore(workdir / "lembretes.json")
    stub.chat = type("C", (), {"add_message": lambda self, t, r: messages.append(t)})()
    stub.notify = notes.append
    stub._inbox_notified = set()
    stub.to_phone = lambda event, text: None  # 0.83: avisos no celular (testados em test_v083)
    tray_app.TrayApp.check_team_inbox(stub)
    assert [r.text for r in stub.reminders.pending()] == ["ligar (de ana)"]
    assert any("criou um lembrete para você" in m for m in messages)
    assert any("1** item(ns) de colegas" in m for m in messages) and len(notes) == 1
    tray_app.TrayApp.check_team_inbox(stub)  # nada novo: não repete
    assert len(notes) == 1 and len(stub.reminders.pending()) == 1
