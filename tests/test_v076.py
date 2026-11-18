"""v0.76.0: /quem, /ausente e /voltei, /avisar-equipe, /encerrar, /historico #etiqueta,
/modelo com cliente e analista, clientes que mais voltaram no painel e /meus-dados."""
from datetime import datetime, timedelta

import pytest

from core import appdb, conversations, handoff, history, notes, presence, query_log, report, storage, team_panel
from core.config import AppSettings
from tests.conftest import pg_settings

needs_pg = pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
NOW = datetime(2026, 11, 17, 10, 0, 0)


def agent_for(settings=None):
    from core.agent import HybridAgent

    return HybridAgent(settings or AppSettings())


def colleague(app_settings, name="joao"):
    db, problem = appdb.open_from_settings(app_settings, analyst=name, machine="PC-02")
    assert db is not None, problem
    return db


# --------------------------- presença: /quem, /ausente, /voltei --------------------------- #
def test_presence_commands_need_the_database(workdir, no_openai_key):
    agent = agent_for()
    for cmd in ("/quem", "/ausente almoço", "/voltei"):
        assert "banco do SupAux" in agent.invoke(cmd)


@needs_pg
def test_who_is_online(app_db, app_settings):
    joao, ana = colleague(app_settings, "joao"), colleague(app_settings, "ana")
    try:
        presence.touch(joao, NOW - timedelta(minutes=1))
        presence.touch(ana, NOW - timedelta(minutes=40))
        presence.touch(app_db, NOW)
        text = presence.who_command(app_db, "maria", NOW)
        assert "| joao | 🟢 online |" in text and "| ana | ⚪ visto há 40 min |" in text
        assert "maria" not in text  # você não aparece na sua própria lista
        assert text.index("joao") < text.index("ana") and "1 colega(s) disponível(is)" in text
    finally:
        joao.close()
        ana.close()


@needs_pg
def test_away_with_time_expires_by_itself(app_db, app_settings):
    joao = colleague(app_settings)
    try:
        presence.touch(joao, NOW)
        assert "até **13:30**" in presence.away_command(joao, "almoço até 13:30", NOW)
        status = presence.team_status(app_db, NOW)["joao"]
        assert presence.label(status, NOW) == "🌙 ausente: almoço até 13:30"
        later = NOW.replace(hour=13, minute=31)
        assert presence.team_status(app_db, later)["joao"]["ausencia"] is None  # voltou sozinho
        assert "/voltei" in presence.away_command(joao, "reunião", NOW)  # sem hora: até dizer /voltei
        assert presence.label(presence.team_status(app_db, NOW)["joao"], NOW) == "🌙 ausente: reunião"
        assert "disponível" in presence.back_command(joao)
        assert presence.label(presence.team_status(app_db, NOW)["joao"], NOW) == "🟢 online"
    finally:
        joao.close()


@needs_pg
def test_away_accepts_a_duration(app_db):
    presence.away_command(app_db, "médico 1h", NOW)
    away = app_db.get_state("ausencia")
    assert away["motivo"] == "médico" and away["ate"] == "2026-11-17T11:00"


@needs_pg
def test_handoff_warns_when_the_colleague_is_away_or_closed(app_db, app_settings):
    joao = colleague(app_settings)
    try:
        assert presence.handoff_warning(app_db, "joao", NOW) == ""  # sem informação: nada a dizer
        presence.touch(joao, NOW)
        assert presence.handoff_warning(app_db, "joao", NOW) == ""
        presence.away_command(joao, "almoço até 13:30", NOW)
        assert "joao está ausente: almoço até 13:30" in presence.handoff_warning(app_db, "joao", NOW)
        presence.back_command(joao)
        assert "não está com o SupAux aberto" in presence.handoff_warning(app_db, "joao", NOW + timedelta(hours=2))
    finally:
        joao.close()


@needs_pg
def test_agent_marks_presence_and_warns_on_pass(app_settings, workdir, no_openai_key):
    agent = agent_for(app_settings)
    joao = colleague(app_settings)
    try:
        agent.warmup()
        from core import team

        assert team.user_name() in presence.team_status(agent.appdb)
        presence.away_command(joao, "férias")
        assert "joao está ausente: férias" in agent.invoke("/passar joao cliente aguarda")
        assert "ausente: férias" in agent.invoke("/quem")
    finally:
        joao.close()
        appdb.set_current(None)


# ---------------------------------- /avisar-equipe ---------------------------------- #
def test_notify_team_needs_a_team(workdir, no_openai_key):
    agent = agent_for()
    assert agent.invoke("/avisar-equipe").startswith("Uso:")
    assert "não está configurada" in agent.invoke("/avisar-equipe sistema fora do ar")


def test_notify_team_through_the_team_folder(workdir, no_openai_key):
    folder = workdir / "equipe"
    for name in ("joao", "ana"):
        handoff.send(folder, "x", name, handoff.KIND_ATTENDANCE, "oi")  # já usaram a pasta
    agent = agent_for(AppSettings(team_folder=str(folder)))
    out = agent.invoke("/avisar-equipe servidor de NF-e fora do ar")
    assert "Aviso enviado para 2 colega(s): ana, joao" in out
    [item] = [i for i in handoff.pending(folder, "joao") if i.kind == handoff.KIND_NOTICE]
    assert "servidor de NF-e fora do ar" in item.text and handoff.kind_label(item) == "📢 aviso"


@needs_pg
def test_notify_team_through_the_database(app_settings, workdir, no_openai_key):
    agent = agent_for(app_settings)
    joao, ana = colleague(app_settings, "joao"), colleague(app_settings, "ana")
    try:
        presence.touch(joao)
        presence.touch(ana)
        out = agent.invoke("/avisar-equipe sistema voltou")
        assert "Aviso enviado para 2 colega(s): ana, joao" in out
        appdb.set_current(joao)
        [item] = handoff.pending(None, "joao")
        assert item.kind == "aviso" and "sistema voltou" in item.text
        assert "📢 aviso" in handoff.inbox_report(None, "joao")
    finally:
        appdb.set_current(None)
        joao.close()
        ana.close()


# ------------------------------------ /encerrar ------------------------------------ #
def test_close_without_attendance(workdir, no_openai_key):
    assert "Ainda não há atendimento" in agent_for().invoke("/encerrar")


def test_close_attendance_records_tags_and_starts_over(workdir, no_openai_key):
    agent = agent_for(AppSettings(attendance_goal_minutes=20))
    agent.invoke("cliente sem emitir nota fiscal")
    first = agent._history_file
    out = agent.invoke("/encerrar resolvido nf-e")
    assert "✅ **Atendimento encerrado**" in out and "🏷 resolvido, nf-e" in out
    assert "✅ dentro da meta de 20 min" in out
    assert agent._history_file is None and agent.transcript == []
    text = first.read_text(encoding="utf-8")
    assert "Atendimento encerrado" in text  # a resposta ficou na conversa encerrada
    assert report.tags_of(text) == ["resolvido", "nf-e"]
    agent.invoke("outro cliente")
    assert agent._history_file != first  # a próxima já é outra conversa


def test_close_attendance_over_the_goal(workdir, no_openai_key):
    agent = agent_for(AppSettings(attendance_goal_minutes=5))
    agent.transcript = [(f"{NOW:%d/%m/%Y %H:%M:%S}", "Usuário", "pergunta"),
                        (f"{NOW + timedelta(minutes=12):%d/%m/%Y %H:%M:%S}", "SupAux", "ok")]
    assert "⚠ acima da meta de 5 min" in agent.invoke("/encerrar")


# ------------------------------- /historico #etiqueta ------------------------------- #
def _conv(folder, stem, *user_msgs):
    folder.mkdir(parents=True, exist_ok=True)
    start = datetime.strptime(stem, "%Y-%m-%d_%H%M%S")
    body = "".join(f"### Usuário — {start + timedelta(minutes=i):%d/%m/%Y %H:%M:%S}\n\n{m}\n\n"
                   for i, m in enumerate(user_msgs))
    (folder / f"{stem}.md").write_text("# x\n\n" + body, encoding="utf-8")


def test_history_filtered_by_tag(tmp_path):
    folder = tmp_path / "conversas"
    _conv(folder, "2026-11-10_090000", "nota rejeitada", "/etiqueta urgente nf-e")
    _conv(folder, "2026-11-11_090000", "impressora", "/encerrar resolvido")
    _conv(folder, "2026-11-12_090000", "nota de novo", "/etiqueta nf-e")
    text = history.history_report(folder, "#nf-e", today=NOW.date())
    assert "**Conversas com #nf-e**" in text and "nota rejeitada" in text and "nota de novo" in text
    assert "impressora" not in text and "Tempo de atendimento com #nf-e" in text
    assert "nota rejeitada" in history.history_report(folder, "#nf-e #urgente", today=NOW.date())
    assert "nota de novo" not in history.history_report(folder, "#nf-e #urgente", today=NOW.date())
    assert "impressora" in history.history_report(folder, "#resolvido", today=NOW.date())
    assert "Nenhuma conversa com a etiqueta **#lgpd**" in history.history_report(folder, "#lgpd", today=NOW.date())
    assert "nota rejeitada" in history.history_report(folder, "rejeitada #nf-e", today=NOW.date())


# --------------------------- /modelo com cliente e analista --------------------------- #
def test_template_fills_client_and_analyst(workdir, no_openai_key):
    from core import team

    (workdir / "data" / "modelos").mkdir(parents=True)
    (workdir / "data" / "modelos" / "retorno.md").write_text(
        "# Retorno\n\nOlá, {cliente}! Aqui é {analista}. Problema resolvido em {data}.", encoding="utf-8")
    notes.NoteBook(workdir / "data" / "notas").add("Padaria Sol | cliente", NOW)
    notes.NoteBook(workdir / "data" / "notas").add("Mercado Lua | cliente", NOW)
    agent = agent_for()
    assert "{cliente}" in agent.invoke("/modelo retorno")  # nenhum cliente na conversa ainda
    agent.invoke("a padaria sol não emite")
    out = agent.invoke("/modelo retorno")
    assert "Olá, Padaria Sol! Aqui é " + team.user_name() in out
    assert "Olá, Maria!" in agent.invoke("/modelo retorno cliente=Maria")  # o que você passa vale mais
    agent.invoke("e o mercado lua também")
    assert "{cliente}" in agent.invoke("/modelo retorno")  # dois clientes: não chuta


# ---------------------------- clientes que mais voltaram ---------------------------- #
@needs_pg
def test_team_panel_lists_returning_clients(app_db, app_settings):
    joao = colleague(app_settings)
    try:
        notes.NoteBook(db=app_db).add("Padaria Sol | contrato", NOW)
        notes.NoteBook(db=app_db).add("Mercado Lua | contrato", NOW)
        now = datetime.now().replace(microsecond=0)
        for db, text in ((app_db, "a padaria sol sem nota"), (joao, "Padaria Sol de novo"),
                         (joao, "mercado lua impressora")):
            conv = conversations.DbDirectory(db).start(now)
            conv.append("Usuário", f"{now:%d/%m/%Y %H:%M:%S}", text)
        text, _ = team_panel.build(query_log.QueryLog(db=app_db), None, 7, "7 dias")
        assert "**Clientes que mais voltaram**" in text and "Padaria Sol (2)" in text
        assert "Mercado Lua (" not in text.split("Clientes que mais voltaram")[1]  # 1 só não é "voltou"
    finally:
        joao.close()


# ----------------------------------- /meus-dados ----------------------------------- #
def test_my_data_without_database():
    text = storage.my_data(None, AppSettings(history_retention_days=90))
    assert "pasta `data\\`" in text and "**90 dias**" in text and ".env" in text


@needs_pg
def test_my_data_lists_only_your_rows(app_db, app_settings):
    from core import feedback, reminders

    joao = colleague(app_settings)
    try:
        conversations.DbDirectory(app_db).start(NOW)
        reminders.ReminderStore(db=app_db).add(NOW + timedelta(hours=1), "x")
        notes.NoteBook(db=app_db).add("Padaria Sol | minha", NOW)
        feedback.record_feedback("p", "r", True, db=joao)  # de outro analista: não conta
        text = storage.my_data(app_db, AppSettings())
        assert "| Conversas | 1 | 17/11/2026 | só você |" in text
        assert "| Notas de clientes | 1 | 17/11/2026 | toda a equipe, com o seu nome |" in text
        assert "Avaliações" not in text and "**não são apagadas**" in text
        assert "/armazenamento exportar" in text
        empty = storage.my_data(joao, AppSettings())
        assert "| Avaliações 👍/👎 | 1 |" in empty and "| Conversas |" not in empty
    finally:
        joao.close()
