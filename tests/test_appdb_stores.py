"""Lembretes, avaliações, uso da base, uso da IA e lacunas no banco do SupAux (PostgreSQL real)."""
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from core import appdb, feedback, kb_usage, knowledge_gaps, reminders, storage, usage
from tests.conftest import pg_settings

needs_pg = pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
NOW = datetime(2026, 11, 4, 10, 0, 0)


def other_analyst(app_settings, name="joao"):
    db, problem = appdb.open_from_settings(app_settings, analyst=name, machine="PC-02")
    assert db is not None, problem
    return db


# ------------------------------- sem servidor ------------------------------- #
def test_explicit_path_never_uses_the_current_database(tmp_path, monkeypatch):
    sentinel = SimpleNamespace(analyst="x")
    monkeypatch.setattr(appdb, "_current", sentinel)
    assert appdb.backend(tmp_path / "a.jsonl", feedback.FEEDBACK_FILE) is None
    assert appdb.backend(None, feedback.FEEDBACK_FILE) is sentinel
    assert appdb.backend(feedback.FEEDBACK_FILE, feedback.FEEDBACK_FILE) is sentinel


def test_files_still_work_when_there_is_no_database(tmp_path):
    path = tmp_path / "f.jsonl"
    assert feedback.record_feedback("pergunta", "resposta", False, path)
    assert feedback.load_feedback(path)[0]["avaliacao"] == "negativa"
    store = reminders.ReminderStore(tmp_path / "l.json")
    r = store.add(NOW + timedelta(hours=1), "ligar")
    assert [x.id for x in store.pending()] == [r.id]


def test_down_database_falls_back_to_files_without_losing_data(dead_db, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert feedback.record_feedback("p", "r", True, db=dead_db)
    assert (tmp_path / "data/feedback.jsonl").exists()
    store = reminders.ReminderStore(db=dead_db)
    r = store.add(NOW + timedelta(minutes=5), "voltar ao cliente")
    assert r.id == 1 and [x.text for x in store.pending()] == ["voltar ao cliente"]
    assert [x.text for x in store.pop_due(NOW + timedelta(hours=1))] == ["voltar ao cliente"]
    kb_usage.record("pergunta", ["a.md"], db=dead_db)
    assert kb_usage.load(db=dead_db)[0]["fontes"] == ["a.md"]


def test_db_failure_is_remembered_so_the_interface_does_not_freeze(dead_db):
    with pytest.raises(appdb.AppDbError):
        dead_db.query("SELECT 1")
    assert dead_db._down_until > 0
    started = __import__("time").monotonic()
    with pytest.raises(appdb.AppDbError, match="indisponível"):
        dead_db.query("SELECT 1")
    assert __import__("time").monotonic() - started < 0.2  # nem tentou conectar de novo


# --------------------------------- lembretes --------------------------------- #
@needs_pg
def test_reminders_are_numbered_per_analyst(app_db, app_settings):
    mine = reminders.ReminderStore(db=app_db)
    a, b = mine.add(NOW + timedelta(hours=2), "b"), mine.add(NOW + timedelta(hours=1), "a")
    assert (a.id, b.id) == (1, 2)
    assert [r.text for r in mine.pending()] == ["a", "b"]  # por horário
    colleague = other_analyst(app_settings)
    try:
        theirs = reminders.ReminderStore(db=colleague)
        assert theirs.pending() == []
        assert theirs.add(NOW, "dele").id == 1
        assert len(mine.pending()) == 2
    finally:
        colleague.close()


@needs_pg
def test_reminder_cancel_and_report_text(app_db):
    store = reminders.ReminderStore(db=app_db)
    store.add(NOW + timedelta(minutes=30), "retornar ao cliente")
    assert "retornar ao cliente" in reminders.report(store, "", NOW)
    assert "cancelado" in reminders.report(store, "cancelar 1", NOW)
    assert "Nenhum lembrete" in reminders.report(store, "", NOW)
    assert "não existe" in reminders.report(store, "cancelar 9", NOW)


@needs_pg
def test_reminder_pop_due_one_shot_and_recurring(app_db):
    store = reminders.ReminderStore(db=app_db)
    store.add(NOW - timedelta(minutes=5), "uma vez")
    store.add(NOW - timedelta(days=3), "todo dia", repeat="dia")
    store.add(NOW + timedelta(hours=1), "depois")
    due = store.pop_due(NOW)
    assert [r.text for r in due] == ["todo dia", "uma vez"]
    left = {r.text: r for r in store.pending()}
    assert set(left) == {"todo dia", "depois"}
    assert left["todo dia"].due > NOW and left["todo dia"].repeat == "dia"
    assert store.pop_due(NOW) == []  # não toca duas vezes


@needs_pg
def test_reminder_create_uses_the_database_through_the_current_backend(current_db):
    store = reminders.ReminderStore()  # sem caminho: usa o banco em uso
    assert "Lembrete #1" in reminders.create(store, "30m ligar")
    assert current_db.scalar("SELECT count(*) FROM lembretes") == 1


@needs_pg
def test_reminders_file_is_imported_once_and_retired(app_db, tmp_path):
    src = tmp_path / "lembretes.json"
    reminders.ReminderStore(src).add(NOW + timedelta(hours=1), "do arquivo")
    reminders.ReminderStore(src).add(NOW + timedelta(hours=2), "outro", "util")
    assert reminders.import_file(app_db, tmp_path) == 2
    assert not src.exists() and list((tmp_path / "importados").glob("lembretes-*.json"))
    assert [r.text for r in reminders.ReminderStore(db=app_db).pending()] == ["do arquivo", "outro"]
    assert reminders.import_file(app_db, tmp_path) == 0


@needs_pg
def test_file_reminders_written_while_down_are_imported_later(app_db, dead_db, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    reminders.ReminderStore(db=dead_db).add(NOW + timedelta(hours=1), "escrito offline")
    assert reminders.import_file(app_db, tmp_path / "data") == 1
    assert [r.text for r in reminders.ReminderStore(db=app_db).pending()] == ["escrito offline"]


# --------------------------------- avaliações --------------------------------- #
@needs_pg
def test_feedback_roundtrip_and_report(current_db):
    assert feedback.record_feedback("Erro 1045 no login", "Veja bloqueado_ate", False)
    assert feedback.record_feedback("Outra", "ok", True)
    entries = feedback.load_feedback()
    assert [e["avaliacao"] for e in entries] == ["negativa", "positiva"]
    assert set(entries[0]) == {"quando", "avaliacao", "pergunta", "resposta"}
    text = feedback.feedback_report()
    assert "👍 1" in text and "Erro 1045" in text


@needs_pg
def test_feedback_is_private_per_analyst(app_db, app_settings):
    feedback.record_feedback("minha", "r", True, db=app_db)
    colleague = other_analyst(app_settings)
    try:
        assert feedback.load_feedback(db=colleague) == []
        feedback.record_feedback("dele", "r", False, db=colleague)
        assert [e["pergunta"] for e in feedback.load_feedback(db=app_db)] == ["minha"]
    finally:
        colleague.close()


@needs_pg
def test_feedback_file_import(app_db, tmp_path):
    src = tmp_path / "feedback.jsonl"
    feedback.record_feedback("p1", "r1", False, src)
    feedback.record_feedback("p2", "r2", True, src)
    with src.open("a", encoding="utf-8") as fh:
        fh.write("linha quebrada\n")
    assert feedback.import_file(app_db, tmp_path) == 2
    assert not src.exists()
    assert [e["pergunta"] for e in feedback.load_feedback(db=app_db)] == ["p1", "p2"]
    assert feedback.import_file(app_db, tmp_path) == 0


@needs_pg
def test_reports_read_feedback_from_the_database(current_db, workdir):
    from core import report

    feedback.record_feedback("pergunta ruim", "r", False)
    key = datetime.now().strftime("%Y-%m")
    assert report.monthly_report(key) is not None


# ------------------------------- uso da base ------------------------------- #
@needs_pg
def test_kb_usage_roundtrip_and_stats(current_db):
    kb_usage.record("como emitir nota", ["manual.md", "manual.md", "nf.md"], now=NOW)
    kb_usage.record("sem resposta", [], now=NOW)
    usage_rows = kb_usage.load()
    assert usage_rows[0]["fontes"] == ["manual.md", "nf.md"] and usage_rows[1]["fontes"] == []
    stats = kb_usage.document_stats("2026-11", usage_rows, [])
    assert stats["manual.md"]["usos"] == 1
    assert kb_usage.unanswered("2026-11", usage_rows)["sem resposta"] == 1


@needs_pg
def test_kb_usage_purge_old_in_database(current_db):
    kb_usage.record("antiga", ["a.md"], now=NOW - timedelta(days=100))
    kb_usage.record("recente", ["b.md"], now=NOW)
    assert kb_usage.purge_old(30, now=NOW) == 1
    assert [e["pergunta"] for e in kb_usage.load()] == ["recente"]
    assert kb_usage.purge_old(0, now=NOW) == 0


@needs_pg
def test_kb_usage_file_import(app_db, tmp_path):
    src = tmp_path / "uso_base.jsonl"
    kb_usage.record("p", ["a.md"], src, now=NOW)
    assert kb_usage.import_file(app_db, tmp_path) == 1
    assert kb_usage.load(db=app_db)[0]["fontes"] == ["a.md"]


# --------------------------------- uso da IA --------------------------------- #
def _msgs(inp, out):
    return [SimpleNamespace(usage_metadata={"input_tokens": inp, "output_tokens": out})]


@needs_pg
def test_ai_usage_accumulates_per_month_in_database(app_db):
    tracker = usage.UsageTracker(db=app_db)
    tracker.record(_msgs(100, 20))
    tracker.record(_msgs(50, 5))
    month = tracker.month()
    assert (month.input_tokens, month.output_tokens, month.requests) == (150, 25, 2)
    assert tracker.month("2000-01").requests == 0
    assert tracker.session.requests == 2


@needs_pg
def test_ai_usage_file_import_adds_to_existing_month(app_db, tmp_path):
    src = tmp_path / "usage.json"
    src.write_text(json.dumps({"2026-10": {"input_tokens": 10, "output_tokens": 2, "requests": 1}}))
    usage.UsageTracker(db=app_db).record(_msgs(1, 1))
    assert usage.import_file(app_db, tmp_path) == 1
    assert usage.UsageTracker(db=app_db).month("2026-10").input_tokens == 10


# ---------------------------------- lacunas ---------------------------------- #
@needs_pg
def test_gap_state_is_kept_in_the_database(app_db):
    gap = knowledge_gaps.Gap(question="como reabrir caixa", tokens=frozenset({"reabrir", "caixa"}), members=[])
    state = knowledge_gaps.GapState(db=app_db)
    state.close(gap, "ignorada")
    state.notified = 3
    state.save()
    again = knowledge_gaps.GapState(db=app_db)
    assert again.notified == 3 and again.is_closed(frozenset({"reabrir", "caixa"}))


@needs_pg
def test_gap_state_file_import(app_db, tmp_path):
    src = tmp_path / "lacunas.json"
    old = knowledge_gaps.GapState(src, db=False)
    old.closed = [{"palavras": ["nota", "fiscal"], "motivo": "ignorada", "pergunta": "nf", "quando": "2026-10-01T10:00:00"}]
    old.notified = 2
    old.save()
    assert knowledge_gaps.import_file(app_db, tmp_path) == 1
    state = knowledge_gaps.GapState(db=app_db)
    assert state.is_closed(frozenset({"nota", "fiscal"})) and state.notified == 2
    assert not src.exists()


# ------------------------------ agente e abertura ------------------------------ #
@needs_pg
def test_agent_imports_old_files_on_warmup(app_settings, workdir, no_openai_key):
    from core.agent import HybridAgent

    data = workdir / "data"
    feedback.record_feedback("pergunta antiga", "r", False, data / "feedback.jsonl")
    reminders.ReminderStore(data / "lembretes.json").add(datetime.now() + timedelta(hours=3), "antigo")
    agent = HybridAgent(app_settings)
    try:
        notice = agent.warmup() or ""
        assert "importados" in notice and "2 registro" in notice
        assert not (data / "feedback.jsonl").exists() and (data / "importados").is_dir()
        assert [e["pergunta"] for e in feedback.load_feedback()] == ["pergunta antiga"]
        assert [r.text for r in agent.reminders.pending()] == ["antigo"]
        assert "importados" not in (agent.warmup() or "")  # só uma vez
    finally:
        appdb.set_current(None)


@needs_pg
def test_agent_slash_commands_use_the_database(app_settings, workdir, no_openai_key):
    from core.agent import HybridAgent

    agent = HybridAgent(app_settings)
    try:
        assert "Lembrete #1" in agent.invoke("/lembrar 30m ligar para o cliente")
        assert "ligar para o cliente" in agent.invoke("/lembretes")
        assert "Nenhuma avaliação" in agent.invoke("/feedback")
        assert not (workdir / "data" / "lembretes.json").exists()
        assert appdb.current().scalar("SELECT count(*) FROM lembretes") == 1
    finally:
        appdb.set_current(None)
