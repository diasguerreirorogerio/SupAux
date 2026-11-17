"""v0.75.0: 10 melhorias (abertura sem travar, /adiar, lembrete ligado à conversa, cliente recorrente,
atendimentos parecidos, /diagnostico com o banco do SupAux, colegas no autocompletar, /nota desfazer,
recebidos no /hoje e o tempo do atendimento no cabeçalho)."""
import json
from datetime import date, datetime, timedelta

import pytest

from core import appdb, conversations, handoff, hints, notes, reminders
from core.config import AppSettings
from tests.conftest import pg_settings

needs_pg = pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
NOW = datetime(2026, 11, 17, 10, 0, 0)


@pytest.fixture(autouse=True)
def _no_fired_reminders():
    reminders._RECENT.clear()
    yield
    reminders._RECENT.clear()


def agent_for(settings=None):
    from core.agent import HybridAgent

    return HybridAgent(settings or AppSettings())


def write_conversation(folder, stem, *questions):
    folder.mkdir(parents=True, exist_ok=True)
    started = datetime.strptime(stem[:17], "%Y-%m-%d_%H%M%S")
    body = "".join(f"### Usuário — {started + timedelta(minutes=i):%d/%m/%Y %H:%M:%S}\n\n{q}\n\n"
                   f"### SupAux — {started + timedelta(minutes=i, seconds=30):%d/%m/%Y %H:%M:%S}\n\nok\n\n"
                   for i, q in enumerate(questions))
    (folder / f"{stem}.md").write_text(f"# Atendimento SupAux — {started:%d/%m/%Y %H:%M}\n\n{body}", encoding="utf-8")


# ------------------------ 1. abertura sem travar a janela ------------------------ #
def test_agent_creation_does_not_connect_to_the_database(workdir, no_openai_key, monkeypatch):
    from core import agent as agent_mod

    calls = []
    monkeypatch.setattr(agent_mod.appdb_module, "open_from_settings",
                        lambda settings: calls.append(1) or (None, "fora do ar"))
    agent = agent_mod.HybridAgent(AppSettings(app_db_host="srv"))
    assert calls == []  # a janela não espera o servidor
    agent.warmup()  # primeira coisa que o worker faz
    assert calls == [1]
    agent.invoke("/ajuda")
    assert calls == [1] and agent.appdb_problem == "fora do ar"


def test_new_agent_drops_the_previous_database(workdir, no_openai_key, monkeypatch):
    sentinel = type("Fake", (), {"close": lambda self: None})()
    monkeypatch.setattr(appdb, "_current", sentinel)
    agent_for()
    assert appdb.current() is None


# ---------------------------------- 2. /adiar ---------------------------------- #
def test_postpone_the_reminder_that_just_fired(tmp_path):
    store = reminders.ReminderStore(tmp_path / "l.json")
    assert "Nenhum lembrete tocou" in reminders.postpone(store, "", NOW)
    store.add(NOW - timedelta(minutes=1), "ligar para a padaria", conversation="2026-11-17_090000")
    [fired] = store.pop_due(NOW)
    text = reminders.postpone(store, "", NOW)
    assert "Adiado para **hoje às 10:10**" in text
    [again] = store.pending()
    assert again.text == "ligar para a padaria" and again.conversation == "2026-11-17_090000"
    assert "Nenhum lembrete tocou" in reminders.postpone(store, "", NOW)  # não adia o mesmo duas vezes


def test_postpone_accepts_minutes_and_clock(tmp_path):
    store = reminders.ReminderStore(tmp_path / "l.json")
    for text in ("a", "b", "c"):
        store.add(NOW - timedelta(minutes=1), text)
    store.pop_due(NOW)
    assert reminders.postpone(store, "xyz", NOW).startswith("⚠")  # prazo inválido: nada muda
    assert "hoje às 10:30" in reminders.postpone(store, "30", NOW)  # número sozinho = minutos
    assert "hoje às 14:30" in reminders.postpone(store, "14:30", NOW)
    assert sorted(r.text for r in store.pending()) == ["b", "c"]  # os dois últimos que tocaram


def test_postpone_a_pending_reminder_by_number(tmp_path):
    store = reminders.ReminderStore(tmp_path / "l.json")
    r = store.add(NOW + timedelta(hours=2), "reunião")
    assert "adiado para **hoje às 13:00**" in reminders.postpone(store, f"#{r.id} 1h", NOW)
    assert store.pending()[0].due == NOW + timedelta(hours=3)
    assert "16:00" in reminders.postpone(store, f"{r.id} 16:00", NOW)
    assert "não existe" in reminders.postpone(store, "#9 1h", NOW)
    assert "⚠" in reminders.postpone(store, f"#{r.id} amanhã", NOW)


def test_fired_message_offers_snooze_and_resume():
    r = reminders.Reminder(1, NOW.isoformat(), "retornar ao cliente", "", "2026-11-17_090000")
    text = reminders.fired_message(r, NOW + timedelta(minutes=5))
    assert "⏰ **Lembrete:** retornar ao cliente (era para 10:00)" in text
    assert "`/adiar 10m`" in text and "`/continuar 2026-11-17_090000`" in text
    plain = reminders.fired_message(reminders.Reminder(2, NOW.isoformat(), "x"), NOW)
    assert "/continuar" not in plain and "era para" not in plain


@needs_pg
def test_postpone_in_the_database(app_db):
    store = reminders.ReminderStore(db=app_db)
    r = store.add(NOW + timedelta(hours=1), "no banco")
    reminders.postpone(store, f"#{r.id} 30m", NOW)
    assert store.pending()[0].due == NOW + timedelta(hours=1, minutes=30)
    assert store.reschedule(99, NOW) is None


# ------------------------- 3. lembrete ligado à conversa ------------------------- #
def test_reminder_remembers_the_conversation_and_resumes_it(workdir, no_openai_key):
    agent = agent_for()
    agent.invoke("o cliente pediu retorno amanhã")
    stem = agent._history_file.stem
    assert "retomar esta conversa" in agent.invoke("/lembrar 30m ligar de volta")
    [r] = agent.reminders.pending()
    assert r.conversation == stem
    assert "↩" in agent.invoke("/lembretes")
    agent.reset()
    agent.invoke("outra coisa")
    assert "retomada" in agent.invoke(f"/continuar {stem}")
    assert agent._history_file.stem == stem
    assert "já é a conversa atual" in agent.invoke(f"/continuar {stem}")
    assert "Não encontrei" in agent.invoke("/continuar 2020-01-01_000000")


def test_old_reminder_files_without_conversation_still_load(tmp_path):
    path = tmp_path / "l.json"
    path.write_text(json.dumps([{"id": 1, "when": NOW.isoformat(), "text": "antigo"}]), encoding="utf-8")
    [r] = reminders.ReminderStore(path).pending()
    assert r.text == "antigo" and r.conversation == ""


@needs_pg
def test_reminder_conversation_survives_export_and_import(app_db, app_settings, tmp_path):
    from core import db_export, storage

    reminders.ReminderStore(db=app_db).add(NOW + timedelta(hours=1), "ligado", conversation="2026-11-17_090000")
    db_export.export_analyst(app_db, tmp_path)
    joao, _ = appdb.open_from_settings(app_settings, analyst="joao", machine="PC")
    try:
        storage.migrate_all(joao, tmp_path)
        assert [r.conversation for r in reminders.ReminderStore(db=joao).pending()] == ["2026-11-17_090000"]
    finally:
        joao.close()


@needs_pg
def test_reminder_conversation_is_kept_in_the_database(app_db):
    assert app_db.schema_version() >= 6
    store = reminders.ReminderStore(db=app_db)
    store.add(NOW - timedelta(minutes=1), "ligado", conversation="2026-11-17_090000")
    [fired] = store.pop_due(NOW)
    assert fired.conversation == "2026-11-17_090000"


def test_stem_detection():
    assert hints.stem_of("2026-11-17_100000") == "2026-11-17_100000"
    assert hints.stem_of(" 2026-11-17_100000_2.md ") == "2026-11-17_100000_2"
    assert hints.stem_of("3") is None and hints.stem_of("2026-11-17") is None


# ----------------------------- 4. cliente recorrente ----------------------------- #
def _seed_client_history(workdir, client="Padaria Sol"):
    notes.NoteBook(workdir / "data" / "notas").add(f"{client} | cliente com contrato", NOW)
    folder = workdir / "data" / "conversas"
    today = date.today()
    for offset, hour in ((1, "090000"), (3, "140000")):
        write_conversation(folder, f"{today - timedelta(days=offset):%Y-%m-%d}_{hour}",
                           f"a {client.lower()} está sem emitir nota")
    write_conversation(folder, f"{today - timedelta(days=20):%Y-%m-%d}_090000", f"{client} antiga")


def test_recurring_client_warning(workdir, no_openai_key):
    _seed_client_history(workdir)
    agent = agent_for()
    reply = agent.invoke("a Padaria Sol ligou de novo sem conseguir emitir")
    assert "Atenção: **Padaria Sol** já procurou o suporte 2 vez(es) nos últimos 7 dias" in reply
    assert "`/cliente Padaria Sol`" in reply
    assert "Atenção" not in agent.invoke("a padaria sol mandou o print")  # uma vez por conversa


def test_no_warning_for_a_first_contact(workdir, no_openai_key):
    notes.NoteBook(workdir / "data" / "notas").add("Mercado Lua | novo cliente", NOW)
    assert "Atenção" not in agent_for().invoke("o Mercado Lua não imprime")


@needs_pg
def test_recurring_counts_colleagues_without_reading_their_text(app_db, app_settings, workdir):
    joao, _ = appdb.open_from_settings(app_settings, analyst="joao", machine="PC")
    try:
        for db in (joao, joao):
            conv = conversations.DbDirectory(db).start(datetime.now())
            conv.append("Usuário", f"{datetime.now():%d/%m/%Y %H:%M:%S}", "Padaria Sol sem sistema")
        mine, colleagues = hints.contacts("Padaria Sol", conversations.HISTORY_DIR, db=app_db)
        assert mine == [] and colleagues == 2
        appdb.set_current(app_db)
        text = hints.recurring_hint("Padaria Sol", conversations.HISTORY_DIR, db=app_db)
        assert "2 com colegas" in text and "sem sistema" not in text
    finally:
        appdb.set_current(None)
        joao.close()


# ----------------------------- 5. atendimentos parecidos ----------------------------- #
def test_similar_attendance_hint_on_the_first_question(workdir, no_openai_key):
    folder = workdir / "data" / "conversas"
    write_conversation(folder, "2026-11-03_090000", "erro 1045 acesso negado no login do sistema")
    write_conversation(folder, "2026-11-04_090000", "impressora fiscal não imprime cupom")
    agent = agent_for()
    reply = agent.invoke("acesso negado com erro 1045 ao fazer login")
    assert "Parecido com um atendimento seu de 03/11/2026 09:00" in reply
    assert "`/continuar 2026-11-03_090000`" in reply
    assert "Parecido com" not in agent.invoke("acesso negado erro 1045 de novo")  # só na 1ª pergunta


def test_similar_command(workdir, no_openai_key):
    folder = workdir / "data" / "conversas"
    write_conversation(folder, "2026-11-03_090000", "erro 1045 acesso negado no login do sistema")
    agent = agent_for()
    assert agent.invoke("/parecidos").startswith("Uso:")
    text = agent.invoke("/parecidos login com acesso negado erro 1045")
    assert "| 03/11/2026 09:00 |" in text and "`/continuar 2026-11-03_090000`" in text
    assert "Não encontrei" in agent.invoke("/parecidos backup do servidor de arquivos")


def test_newest_reads_only_the_most_recent(workdir):
    folder = workdir / "data" / "conversas"
    for day in range(1, 6):
        write_conversation(folder, f"2026-11-0{day}_090000", f"pergunta {day}")
    assert [c.stem for c in conversations.newest(conversations.HISTORY_DIR, 2)] == \
        ["2026-11-05_090000", "2026-11-04_090000"]


@needs_pg
def test_newest_is_a_limited_query_in_the_database(current_db):
    d = conversations.DbDirectory(current_db)
    for day in range(1, 6):
        d.start(datetime(2026, 11, day, 9, 0))
    assert [c.stem for c in conversations.newest(conversations.HISTORY_DIR, 2)] == \
        ["2026-11-05_090000", "2026-11-04_090000"]
    assert [c.stem for c in conversations.newest(conversations.HISTORY_DIR, 5, "2026-11-03_*.md")] == \
        ["2026-11-03_090000"]


# ------------------------ 6. /diagnostico com o banco do SupAux ------------------------ #
def test_diagnostics_mentions_the_supaux_database(workdir, no_openai_key):
    assert "| ⚠ | Banco do SupAux | não configurado" in agent_for().invoke("/diagnostico")


@needs_pg
def test_diagnostics_checks_the_supaux_database(app_settings, workdir, no_openai_key):
    agent = agent_for(app_settings)
    try:
        assert "| ✅ | Banco do SupAux |" in agent.invoke("/diagnostico")
        (workdir / "data" / "feedback.jsonl").write_text("{}\n", encoding="utf-8")
        assert "1 arquivo(s) esperando para entrar no banco" in agent.invoke("/diagnostico")
    finally:
        appdb.set_current(None)


# ------------------------------ 7. colegas no autocompletar ------------------------------ #
def test_no_colleagues_without_team_or_database(workdir, no_openai_key):
    catalog = agent_for().completion_catalog()
    assert catalog.args["/passar"] == [] and catalog.args["/lembrar-para"] == []


@needs_pg
def test_colleagues_come_from_the_database(app_settings, workdir, no_openai_key):
    from core import team

    agent = agent_for(app_settings)
    try:
        assert agent.appdb is not None  # no aplicativo, o warmup abre o banco antes de tudo
        handoff.send(None, "joao", "ana", handoff.KIND_ATTENDANCE, "oi")
        agent.appdb.set_state("versao_vista", "0.75.0", analyst=team.user_name())
        names = [n for n, _ in agent.completion_catalog().args["/passar"]]
        assert names == ["ana", "joao"]  # você mesmo não aparece
    finally:
        appdb.set_current(None)


# --------------------------------- 8. /nota desfazer --------------------------------- #
def test_undo_last_note_in_files(tmp_path):
    book = notes.NoteBook(tmp_path / "notas", author="maria")
    assert "nenhuma nota" in book.add("desfazer")
    book.add("Padaria Sol | primeira", NOW)
    book.add("Padaria Sol | segunda com erro", NOW + timedelta(minutes=1))
    assert "segunda com erro" in book.add("desfazer")
    assert [t for _, t in book.load("Padaria Sol")[1]] == ["primeira"]
    assert "primeira" in book.add("desfazer")
    assert not (tmp_path / "notas" / "padaria_sol.md").exists()  # era a única: o arquivo sai


@needs_pg
def test_undo_last_note_only_touches_your_own(app_db, app_settings, tmp_path):
    joao, _ = appdb.open_from_settings(app_settings, analyst="joao", machine="PC")
    try:
        notes.NoteBook(tmp_path, db=app_db).add("Padaria Sol | minha", NOW)
        notes.NoteBook(tmp_path, db=joao).add("Padaria Sol | do joao", NOW + timedelta(minutes=1))
        assert "minha" in notes.NoteBook(tmp_path, db=app_db).add("desfazer")
        assert [t for _, t in notes.NoteBook(tmp_path, db=app_db).load("Padaria Sol")[1]] == ["do joao *(joao)*"]
        assert "nenhuma nota" in notes.NoteBook(tmp_path, db=app_db).add("desfazer")
    finally:
        joao.close()


# ------------------------------- 9. recebidos no /hoje ------------------------------- #
def test_today_without_team_has_no_inbox_section(workdir, no_openai_key):
    assert "Recebidos de colegas" not in agent_for().invoke("/hoje")


@needs_pg
def test_today_shows_items_from_colleagues(app_settings, workdir, no_openai_key):
    from core import team

    agent = agent_for(app_settings)
    try:
        assert "- nada novo" in agent.invoke("/hoje")
        handoff.send(None, "joao", team.user_name(), handoff.KIND_ATTENDANCE, "cliente Silva aguarda retorno")
        text = agent.invoke("/hoje")
        assert "📨 atendimento de **joao**" in text and "cliente Silva aguarda retorno" in text
        assert "`/recebidos <nº>`" in text
    finally:
        appdb.set_current(None)


# --------------------------- 10. tempo do atendimento no cabeçalho --------------------------- #
def _talk(agent, minutes):
    agent.transcript = [(f"{NOW:%d/%m/%Y %H:%M:%S}", "Usuário", "pergunta"),
                        (f"{NOW + timedelta(minutes=minutes):%d/%m/%Y %H:%M:%S}", "SupAux", "resposta")]


def test_header_shows_attendance_time(workdir, no_openai_key):
    agent = agent_for()
    assert "⏱" not in agent.status()[0]
    _talk(agent, 12)
    assert agent.attendance_seconds() == 720
    assert "· ⏱ 12 min" in agent.status()[0]
    agent.transcript = [(f"{NOW:%d/%m/%Y %H:%M:%S}", "Usuário", "/ajuda"),
                        (f"{NOW + timedelta(minutes=9):%d/%m/%Y %H:%M:%S}", "SupAux", "ajuda")]
    assert "⏱" not in agent.status()[0]  # só comandos não é atendimento


def test_header_compares_with_the_goal(workdir, no_openai_key):
    agent = agent_for(AppSettings(attendance_goal_minutes=20))
    _talk(agent, 12)
    assert "⏱ 12 min / meta 20 min" in agent.status()[0]
    _talk(agent, 25)
    assert "⏱ 25 min ⚠ meta 20 min" in agent.status()[0]
    _talk(agent, 45)  # pausa longa não conta
    assert "⏱" not in agent.status()[0]
