"""Histórico de conversas no banco do SupAux (e os relatórios que o leem)."""
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from core import appdb, conversations, history, report
from tests.conftest import pg_settings

needs_pg = pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")


def write(db, stem, *messages, analyst=None):
    """Cria uma conversa no banco com (quem, quando, texto)..."""
    d = conversations.DbDirectory(db)
    started = datetime.strptime(stem[:17], "%Y-%m-%d_%H%M%S")
    header = f"# Atendimento SupAux — {started:%d/%m/%Y %H:%M}\n\n"
    body = "".join(f"### {who} — {when}\n\n{text}\n\n" for who, when, text in messages)
    db.execute("INSERT INTO conversas (analista, stem, iniciada, texto) VALUES (%s, %s, %s, %s)",
               (analyst or db.analyst, stem, started, header + body))
    return d


# ----------------------------- sem servidor ----------------------------- #
def test_resolve_keeps_plain_directories(tmp_path):
    assert conversations.resolve(tmp_path / "x") == tmp_path / "x"
    assert conversations.resolve(conversations.HISTORY_DIR) == conversations.HISTORY_DIR


def test_file_mode_conversation_roundtrip(tmp_path):
    cur = conversations.append_message(None, "Usuário", "04/11/2026 10:00:00", "oi", tmp_path)
    cur = conversations.append_message(cur, "Assistente", "04/11/2026 10:00:01", "olá", tmp_path)
    assert isinstance(cur, Path) and cur.parent == tmp_path
    assert history.parse_conversation(cur) == [("04/11/2026 10:00:00", "Usuário", "oi"),
                                               ("04/11/2026 10:00:01", "Assistente", "olá")]


def test_down_database_writes_conversation_to_file(dead_db, tmp_path, monkeypatch):
    monkeypatch.setattr(appdb, "_current", dead_db)
    cur = conversations.append_message(None, "Usuário", "04/11/2026 10:00:00", "oi", tmp_path)
    monkeypatch.setattr(appdb, "_current", None)
    assert isinstance(cur, Path)
    assert conversations.HISTORY_DIR != tmp_path  # diretório explícito: continua em arquivo
    assert "oi" in cur.read_text(encoding="utf-8")


# ----------------------------- com PostgreSQL real ----------------------------- #
@needs_pg
def test_new_conversation_goes_to_the_database(current_db, workdir):
    cur = conversations.append_message(None, "Usuário", "04/11/2026 10:00:00", "primeira")
    cur = conversations.append_message(cur, "Assistente", "04/11/2026 10:00:02", "resposta")
    assert isinstance(cur, conversations.DbConversation)
    assert not (workdir / "data" / "conversas").exists()
    text = current_db.scalar("SELECT texto FROM conversas WHERE stem = %s", (cur.stem,))
    assert text.startswith("# Atendimento SupAux") and "### Usuário — 04/11/2026 10:00:00\n\nprimeira" in text
    assert history.parse_conversation(cur) == []  # o objeto guarda a foto de quando abriu...
    [again] = conversations.DbDirectory(current_db).glob("*.md")
    assert [m[1] for m in history.parse_conversation(again)] == ["Usuário", "Assistente"]


@needs_pg
def test_two_conversations_in_the_same_second_do_not_mix(current_db, monkeypatch):
    fixed = datetime(2026, 11, 4, 10, 0, 0)
    d = conversations.DbDirectory(current_db)
    a, b = d.start(fixed), d.start(fixed)
    assert (a.stem, b.stem) == ("2026-11-04_100000", "2026-11-04_100000_2")


@needs_pg
def test_glob_patterns(current_db):
    for stem in ("2026-10-31_090000", "2026-11-03_090000", "2026-11-04_090000", "2026-11-04_150000"):
        write(current_db, stem, ("Usuário", "04/11/2026 09:00:00", "pergunta"))
    d = conversations.DbDirectory(current_db)
    assert len(d.glob("*.md")) == 4
    assert [c.stem for c in d.glob("2026-11-*.md")] == ["2026-11-03_090000", "2026-11-04_090000", "2026-11-04_150000"]
    assert [c.name for c in d.glob("2026-11-04_*.md")] == ["2026-11-04_090000.md", "2026-11-04_150000.md"]
    assert d.glob("2026-12-*.md") == []


@needs_pg
def test_conversations_are_private_per_analyst(current_db, app_settings):
    write(current_db, "2026-11-04_090000", ("Usuário", "04/11/2026 09:00:00", "minha"))
    other, _ = appdb.open_from_settings(app_settings, analyst="joao", machine="PC-02")
    try:
        write(other, "2026-11-04_100000", ("Usuário", "04/11/2026 10:00:00", "dele"))
        assert [c.stem for c in conversations.DbDirectory(current_db).glob("*.md")] == ["2026-11-04_090000"]
    finally:
        other.close()


@needs_pg
def test_history_report_search_and_links(current_db, workdir):
    write(current_db, "2026-11-03_090000", ("Usuário", "03/11/2026 09:00:00", "erro 1045 no login"),
          ("Assistente", "03/11/2026 09:00:05", "veja bloqueado_ate"))
    write(current_db, "2026-11-04_090000", ("Usuário", "04/11/2026 09:00:00", "nota fiscal rejeitada"))
    out = history.history_report(conversations.HISTORY_DIR, "1045", today=date(2026, 11, 4))
    assert "erro 1045" in out and "03/11/2026 09:00" in out and "Contato" in out
    link = out.split("](")[1].split(")")[0]
    assert link.startswith("file://") and "2026-11-03_090000.md" in link
    cached = workdir / "data" / "cache" / "conversas" / "2026-11-03_090000.md"
    assert "erro 1045" in cached.read_text(encoding="utf-8")
    assert "Nenhuma conversa anterior menciona" in history.history_report(conversations.HISTORY_DIR, "xyz")


@needs_pg
def test_history_report_excludes_the_current_conversation(current_db):
    write(current_db, "2026-11-03_090000", ("Usuário", "03/11/2026 09:00:00", "antiga"))
    cur = conversations.append_message(None, "Usuário", "04/11/2026 10:00:00", "atual")
    out = history.history_report(conversations.HISTORY_DIR, "", current=cur)
    assert "antiga" in out and "atual" not in out


@needs_pg
def test_continue_menu_and_resume_use_the_database(app_settings, workdir, no_openai_key):
    from core.agent import HybridAgent

    agent = HybridAgent(app_settings)
    try:
        write(agent.appdb, "2026-11-03_090000", ("Usuário", "03/11/2026 09:00:00", "problema com o certificado"),
              ("Assistente", "03/11/2026 09:00:05", "renove o certificado"))
        assert "problema com o certificado" in agent.invoke("/continuar")
        assert "retomada" in agent.invoke("/continuar 1")
        agent.invoke("/ajuda")
        [conv] = [c for c in conversations.DbDirectory(agent.appdb).glob("*.md")]
        assert conv.stem == "2026-11-03_090000"  # continuou no mesmo registro, sem abrir outro
        assert "/ajuda" in conv.read_text()
        assert not (workdir / "data" / "conversas").exists()
    finally:
        appdb.set_current(None)


@needs_pg
def test_agent_saves_history_in_the_database_and_reports_read_it(app_settings, workdir, no_openai_key):
    from core.agent import HybridAgent

    agent = HybridAgent(app_settings)
    try:
        agent.invoke("/etiqueta urgente")
        agent.invoke("/lembrar 30m ligar")
        month = datetime.now().strftime("%Y-%m")
        rows = agent.appdb.scalar("SELECT count(*) FROM conversas")
        assert rows == 1 and not (workdir / "data" / "conversas").exists()
        assert "urgente" in agent.invoke("/relatorio")
        assert "Atendimentos" in agent.invoke("/hoje") or "atendimento" in agent.invoke("/hoje").lower()
        assert agent.invoke("/historico") is not None
        assert month  # sanity
    finally:
        appdb.set_current(None)


@needs_pg
def test_report_functions_read_the_database(current_db):
    write(current_db, "2026-11-03_090000", ("Usuário", "03/11/2026 09:00:00", "como emitir nota"),
          ("Assistente", "03/11/2026 09:02:00", "ok"), ("Usuário", "03/11/2026 09:10:00", "como emitir nota"))
    text = report.monthly_report("2026-11")
    assert "2026" in text or "novembro" in text.lower()
    table = report.conversations_table("2026-11")
    assert len(table.rows) == 1
    assert len(report.period_paths(conversations.HISTORY_DIR, ["2026-11-03"])) == 1
    assert "emitir nota" in report.frequent_questions(conversations.HISTORY_DIR, datetime(2026, 11, 4), days=30)


@needs_pg
def test_retention_purges_only_old_conversations(current_db):
    write(current_db, "2026-01-01_090000", ("Usuário", "01/01/2026 09:00:00", "velha"))
    write(current_db, "2026-11-03_090000", ("Usuário", "03/11/2026 09:00:00", "recente"))
    assert history.purge_old(conversations.HISTORY_DIR, 30, now=datetime(2026, 11, 4)) == 1
    assert [c.stem for c in conversations.DbDirectory(current_db).glob("*.md")] == ["2026-11-03_090000"]
    assert history.purge_old(conversations.HISTORY_DIR, 0) == 0


@needs_pg
def test_old_conversation_files_are_imported_once(app_db, tmp_path):
    folder = tmp_path / "conversas"
    folder.mkdir()
    for stem, text in (("2026-10-01_090000", "primeira"), ("2026-10-02_090000", "segunda")):
        (folder / f"{stem}.md").write_text(
            f"# Atendimento SupAux\n\n### Usuário — 01/10/2026 09:00:00\n\n{text}\n\n", encoding="utf-8")
    assert conversations.import_files(app_db, tmp_path) == 2
    assert conversations.import_files(app_db, tmp_path) == 0
    assert app_db.scalar("SELECT count(*) FROM conversas") == 2
    assert app_db.scalar("SELECT iniciada FROM conversas WHERE stem = '2026-10-02_090000'") == datetime(2026, 10, 2, 9, 0)
    assert sorted(p.name[:17] for p in (folder / "importados").glob("*.md")) == ["2026-10-01_090000", "2026-10-02_090000"]
    assert list(folder.glob("*.md")) == []


@needs_pg
def test_fallback_file_conversation_is_merged_into_the_database_conversation(app_db, tmp_path):
    write(app_db, "2026-11-04_090000", ("Usuário", "04/11/2026 09:00:00", "no banco"))
    folder = tmp_path / "conversas"
    folder.mkdir()
    (folder / "2026-11-04_090000.md").write_text(
        "### Usuário — 04/11/2026 09:05:00\n\nescrito com o banco fora do ar\n\n", encoding="utf-8")
    assert conversations.import_files(app_db, tmp_path) == 1
    text = app_db.scalar("SELECT texto FROM conversas WHERE stem = '2026-11-04_090000'")
    assert "no banco" in text and "fora do ar" in text


@needs_pg
def test_listing_includes_files_written_while_the_database_was_down(current_db, workdir):
    write(current_db, "2026-11-03_090000", ("Usuário", "03/11/2026 09:00:00", "no banco"))
    folder = workdir / "data" / "conversas"
    folder.mkdir(parents=True)
    (folder / "2026-11-04_090000.md").write_text(
        "# x\n\n### Usuário — 04/11/2026 09:00:00\n\nem arquivo\n\n", encoding="utf-8")
    names = [c.name for c in sorted(conversations.resolve(conversations.HISTORY_DIR).glob("*.md"))]
    assert names == ["2026-11-03_090000.md", "2026-11-04_090000.md"]


# ------------------------- versão vista (novidades) ------------------------- #
@needs_pg
def test_whatsnew_state_lives_in_the_database(current_db, workdir):
    from core import whatsnew

    (workdir / "data").mkdir(exist_ok=True)
    (workdir / "data" / "versao_vista.txt").write_text("0.71.0", encoding="utf-8")
    first = whatsnew.check_update("0.72.0")
    assert first is None or "0.72.0" in first
    assert current_db.get_state("versao_vista") == "0.72.0"
    assert not (workdir / "data" / "versao_vista.txt").exists()  # o arquivo antigo foi substituído
    assert whatsnew.check_update("0.72.0") is None  # já visto


@needs_pg
def test_whatsnew_falls_back_to_file_when_database_is_down(dead_db, workdir, monkeypatch):
    from core import whatsnew

    monkeypatch.setattr(appdb, "_current", dead_db)
    whatsnew.check_update("0.72.0")
    monkeypatch.setattr(appdb, "_current", None)
    assert (workdir / "data" / "versao_vista.txt").read_text(encoding="utf-8") == "0.72.0"
