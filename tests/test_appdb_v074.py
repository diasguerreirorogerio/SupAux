"""v0.74.0: reconexão automática, indicador no cabeçalho, cópia dos dados do banco e painel da equipe."""
import json
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from core import (appdb, conversations, db_export, feedback, kb_usage, monitors, notes, reminders, storage,
                  team_panel, usage)
from core.config import AppSettings
from tests.conftest import pg_settings

needs_pg = pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
NOW = datetime(2026, 11, 17, 10, 0, 0)


def as_user(app_settings, name):
    db, problem = appdb.open_from_settings(app_settings, analyst=name, machine="PC")
    assert db is not None, problem
    return db


# ------------------------------- sem servidor ------------------------------- #
def test_pending_files_lists_only_known_data(tmp_path):
    data = tmp_path / "data"
    (data / "conversas").mkdir(parents=True)
    (data / "notas").mkdir()
    (data / "feedback.jsonl").write_text("{}\n", encoding="utf-8")
    (data / "conversas" / "2026-11-17_100000.md").write_text("# x\n", encoding="utf-8")
    (data / "notas" / "padaria.md").write_text("# Padaria\n", encoding="utf-8")
    (data / "glossario.txt").write_text("x", encoding="utf-8")  # documento: nunca vai para o banco
    (data / "conversas" / "importados").mkdir()
    (data / "conversas" / "importados" / "velha.md").write_text("x", encoding="utf-8")
    names = sorted(p.relative_to(data).as_posix() for p in storage.pending_files(data))
    assert names == ["conversas/2026-11-17_100000.md", "feedback.jsonl", "notas/padaria.md"]
    assert storage.pending_files(tmp_path / "nada") == []


def test_status_mark_without_database_is_empty(workdir, no_openai_key):
    from core.agent import HybridAgent

    agent = HybridAgent(AppSettings())
    assert "banco" not in agent.status()[0]
    assert agent.storage_tick() is None


def test_status_mark_when_database_is_down(workdir, no_openai_key):
    from core.agent import HybridAgent

    agent = HybridAgent(AppSettings(app_db_host="127.0.0.1", app_db_port=1))
    assert "⚠ banco fora (usando arquivos)" in agent.status()[0]


def test_reconnect_waits_between_attempts(workdir, no_openai_key, monkeypatch):
    from core import agent as agent_mod

    agent = agent_mod.HybridAgent(AppSettings(app_db_host="127.0.0.1", app_db_port=1))
    assert agent.appdb_problem  # a abertura (no aplicativo, o warmup do worker) já tentou uma vez
    calls = []
    monkeypatch.setattr(agent_mod.appdb_module, "open_from_settings",
                        lambda settings: calls.append(1) or (None, "ainda fora"))
    start = agent._appdb_retry_at
    assert agent.storage_tick(now=start + 10) is None and calls == []  # cedo demais
    assert agent.storage_tick(now=start + agent_mod.APPDB_RETRY_S + 1) is None and calls == [1]
    assert agent.storage_tick(now=start + agent_mod.APPDB_RETRY_S + 5) is None and calls == [1]
    assert agent.appdb_problem == "ainda fora"


def test_export_command_without_database():
    assert "já estão em arquivos" in db_export.export_command(None)


def test_backup_without_database_has_no_bank_folder(workdir):
    from core.backup import create_backup

    path, _ = create_backup(workdir / "bk", AppSettings())
    with zipfile.ZipFile(path) as zf:
        assert not any(n.startswith("banco/") for n in zf.namelist())
        assert "banco/" not in zf.read("LEIA-ME.txt").decode("utf-8")


# ----------------------------- com PostgreSQL real ----------------------------- #
@needs_pg
def test_status_mark_with_database(app_settings, workdir, no_openai_key):
    from core.agent import HybridAgent

    agent = HybridAgent(app_settings)
    try:
        assert agent.status()[0].endswith("· 🗄 banco")
        agent.appdb._mark_down("teste")
        assert "⚠ banco fora" in agent.status()[0]
    finally:
        appdb.set_current(None)


@needs_pg
def test_database_back_after_startup_is_picked_up_and_files_imported(app_settings, workdir, no_openai_key):
    from core import agent as agent_mod

    real_port = app_settings.app_db_port
    app_settings.app_db_port = 1  # fora do ar na abertura
    agent = agent_mod.HybridAgent(app_settings)
    try:
        assert agent.appdb is None and agent.appdb_problem
        assert "Lembrete #1" in agent.invoke("/lembrar 30m ligar para o cliente")  # vai para arquivo
        assert (workdir / "data" / "lembretes.json").exists()
        conv = agent._history_file
        assert isinstance(conv, Path) and conv.exists()

        app_settings.app_db_port = real_port  # o servidor voltou
        notice = agent.storage_tick(now=agent._appdb_retry_at + agent_mod.APPDB_RETRY_S + 1)
        assert notice and "voltou" in notice and "importados" in notice
        assert appdb.current() is agent.appdb and agent.query_log.db is agent.appdb
        assert "🗄 banco" in agent.status()[0]
        assert not (workdir / "data" / "lembretes.json").exists()
        assert [r.text for r in agent.reminders.pending()] == ["ligar para o cliente"]

        # a conversa em andamento passou para o banco e continua nele, sem abrir outra
        assert isinstance(agent._history_file, conversations.DbConversation)
        agent.invoke("/lembretes")
        assert agent.appdb.scalar("SELECT count(*) FROM conversas") == 1
        text = agent.appdb.scalar("SELECT texto FROM conversas")
        assert "/lembrar 30m" in text and "/lembretes" in text
        assert storage.pending_files() == []
        assert agent.storage_tick(now=10**9) is None  # nada mais a fazer
    finally:
        appdb.set_current(None)


@needs_pg
def test_files_written_during_an_outage_are_imported_when_it_answers_again(app_settings, workdir, no_openai_key):
    from core.agent import HybridAgent

    agent = HybridAgent(app_settings)
    try:
        agent.appdb._mark_down("queda")
        assert feedback.record_feedback("pergunta offline", "r", False)  # vai para arquivo
        assert (workdir / "data" / "feedback.jsonl").exists()
        assert agent.storage_tick() is None  # ainda no intervalo de espera: nem tenta
        agent.appdb._down_until = 0.0  # o intervalo passou e o servidor responde
        notice = agent.storage_tick()
        assert notice and "1 registro" in notice
        assert [e["pergunta"] for e in feedback.load_feedback()] == ["pergunta offline"]
        assert agent.storage_tick() is None
    finally:
        appdb.set_current(None)


def _seed(db):
    store = reminders.ReminderStore(db=db)
    store.add(NOW + timedelta(hours=1), "ligar para a padaria")
    store.add(NOW + timedelta(days=1), "conferir fila", "util")
    feedback.record_feedback("erro 1045", "veja bloqueado_ate", False, db=db)
    kb_usage.record("como emitir nota", ["manual.md"], db=db, now=NOW)
    usage.UsageTracker(db=db)._persist(usage.Totals(100, 20, 1))
    monitors.MonitorStore(db=db).upsert(monitors.Monitor("bloqueios", 5, {"min": "5"}))
    db.execute("INSERT INTO atalhos (analista, nome, comando) VALUES (%s, 'sl', '/rodar sessoes_lentas')",
               (db.analyst,))
    notes.NoteBook(db=db).add("Padaria Sol | trocou o certificado", NOW)
    d = conversations.DbDirectory(db)
    conv = d.start(NOW)
    conv.append("Usuário", "17/11/2026 10:00:00", "minha pergunta")
    db.set_state("lacunas", {"encerradas": [{"palavras": ["nota"], "motivo": "ignorada"}], "avisadas": 1})


@needs_pg
def test_export_writes_legacy_formats(app_db, tmp_path):
    _seed(app_db)
    done = db_export.export_analyst(app_db, tmp_path / "out")
    out = tmp_path / "out"
    assert done == {"conversas": 1, "lembretes": 2, "avaliações": 1, "uso da base": 1, "uso da IA": 1,
                    "monitores": 1, "atalhos": 1, "notas": 1, "lacunas": 1}
    assert [r["text"] for r in json.loads((out / "lembretes.json").read_text(encoding="utf-8"))] == \
        ["ligar para a padaria", "conferir fila"]
    assert json.loads((out / "feedback.jsonl").read_text(encoding="utf-8").splitlines()[0])["avaliacao"] == "negativa"
    assert "sl = /rodar sessoes_lentas" in (out / "atalhos.txt").read_text(encoding="utf-8")
    assert "trocou o certificado" in (out / "notas" / "padaria_sol.md").read_text(encoding="utf-8")
    assert "minha pergunta" in (out / "conversas" / "2026-11-17_100000.md").read_text(encoding="utf-8")
    assert json.loads((out / "usage.json").read_text(encoding="utf-8"))[f"{datetime.now():%Y-%m}"]["requests"] == 1


@needs_pg
def test_export_then_import_restores_everything(app_db, app_settings, tmp_path):
    _seed(app_db)
    db_export.export_analyst(app_db, tmp_path / "data")
    joao = as_user(app_settings, "joao")
    try:
        assert db_export.export_analyst(joao, tmp_path / "vazio") == {}  # não leva dados de outro analista
        storage.migrate_all(joao, tmp_path / "data")  # restaurar = os mesmos importadores
        assert db_export.export_analyst(joao, tmp_path / "restaurado").keys() == \
            db_export.export_analyst(app_db, tmp_path / "original").keys()
        assert [r.text for r in reminders.ReminderStore(db=joao).pending()] == \
            ["ligar para a padaria", "conferir fila"]
        assert storage.pending_files(tmp_path / "data") == []
    finally:
        joao.close()


@needs_pg
def test_export_command_creates_a_folder(current_db, workdir):
    assert "ainda não tem dados" in db_export.export_command(current_db)
    _seed(current_db)
    text = db_export.export_command(current_db, now=NOW)
    folder = workdir / "data" / "exportacoes" / "banco_maria_2026-11-17_100000"
    assert "Cópia dos seus dados" in text and folder.is_dir() and (folder / "lembretes.json").exists()
    assert storage.pending_files() == []  # exportações não são confundidas com dados pendentes


@needs_pg
def test_backup_includes_a_copy_of_the_database(current_db, workdir):
    from core.backup import create_backup

    _seed(current_db)
    path, count = create_backup(workdir / "bk", AppSettings())
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        assert "banco/lembretes.json" in names and "banco/conversas/2026-11-17_100000.md" in names
        assert "banco/" in zf.read("LEIA-ME.txt").decode("utf-8")
        assert not any(n.startswith("banco/consultas") for n in names)  # auditoria fica no banco
    assert count >= 9


@needs_pg
def test_storage_report_warns_about_pending_files(current_db, workdir, app_settings):
    (workdir / "data" / "feedback.jsonl").write_text('{"quando": "2026-11-17T10:00:00"}\n', encoding="utf-8")
    text = storage.command(current_db, "", app_settings, "")
    assert "1 arquivo(s) aguardando importação" in text and "feedback.jsonl" in text
    assert "exportar" in text
    assert "Cópia dos seus dados" in storage.command(current_db, "", app_settings, "exportar") \
        or "ainda não tem dados" in storage.command(current_db, "", app_settings, "exportar")


@needs_pg
def test_team_panel_shows_attendance_and_ratings(app_db, app_settings):
    from core import query_log

    joao = as_user(app_settings, "joao")
    try:
        now = datetime.now().replace(microsecond=0)
        for db, minutes in ((app_db, 12), (joao, 0)):
            conv = conversations.DbDirectory(db).start(now)
            conv.append("Usuário", f"{now:%d/%m/%Y %H:%M:%S}", "pergunta")
            conv.append("Assistente", f"{now + timedelta(minutes=minutes):%d/%m/%Y %H:%M:%S}", "resposta")
        feedback.record_feedback("p", "r", True, db=app_db)
        feedback.record_feedback("p", "r", False, db=joao)
        text, table = team_panel.build(query_log.QueryLog(db=app_db), None, 7, "7 dias")
        assert "**2** atendimento(s)" in text and "| Atendimentos | Tempo | 👍 | 👎 |" in text
        by_name = {r[0]: r for r in table.rows}
        cols = table.columns
        assert by_name["maria"][cols.index("atendimentos")] == 1
        assert by_name["maria"][cols.index("minutos_atendimento")] == 12
        assert by_name["maria"][cols.index("positivas")] == 1 and by_name["joao"][cols.index("negativas")] == 1
        assert "pergunta" not in text  # só números, nunca o conteúdo das conversas
    finally:
        joao.close()
