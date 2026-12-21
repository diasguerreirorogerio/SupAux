"""v0.98.0: banco de horas por cliente (/horas), aviso perto do limite e linha no /relatorio."""
from datetime import datetime, timedelta

import pytest

import core.agent as agent_mod
from core import hours_bank as hb
from core.config import AppSettings
from core.notes import NoteBook

NOW = datetime(2026, 12, 18, 15, 0)


def conversation(folder, start: datetime, client_text: str, minutes: int):
    """Conversa com mensagens a cada 10 min até completar `minutes` de atendimento."""
    folder.mkdir(parents=True, exist_ok=True)
    stamps = [start + timedelta(minutes=m) for m in range(0, minutes + 1, 10)]
    body = [f"# Atendimento SupAux — {start:%d/%m/%Y %H:%M}", ""]
    for n, when in enumerate(stamps):
        who = "Usuário" if n % 2 == 0 else "SupAux"
        text = client_text if n == 0 else "ok"
        body += [f"### {who} — {when:%d/%m/%Y %H:%M:%S}", "", text, ""]
    (folder / f"{start:%Y-%m-%d_%H%M%S}.md").write_text("\n".join(body), encoding="utf-8")


@pytest.fixture
def setup(tmp_path):
    book = NoteBook(tmp_path / "notas", author="ana")
    book.add("Padaria Silva | banco de horas: 2h por mês", now=datetime(2026, 12, 1, 8))
    book.add("Mercado Sol | horas contratadas: 10h", now=datetime(2026, 12, 1, 8, 1))
    book.add("Loja Livre | ligou ontem", now=datetime(2026, 12, 1, 8, 2))
    history = tmp_path / "conversas"
    conversation(history, datetime(2026, 12, 2, 9), "a padaria silva não emite nota", 60)
    conversation(history, datetime(2026, 12, 3, 9), "padaria silva de novo, impressora", 40)
    conversation(history, datetime(2026, 12, 4, 9), "mercado sol travou o caixa", 30)
    conversation(history, datetime(2026, 11, 20, 9), "padaria silva em novembro", 90)
    return book, history


@pytest.mark.parametrize("text, expected", [
    ("banco de horas: 10h por mês", 600), ("horas contratadas: 15", 900), ("Banco de horas 7h30", 450),
    ("pacote de horas 40 horas", 2400), ("banco de horas: sem", 0), ("ligou às 10h", None),
    ("prazo: 30 min", None),
])
def test_parse_note(text, expected):
    assert hb.parse_note(text) == expected


def test_usage_and_table(setup):
    book, history = setup
    items, source = hb.usage(book, "2026-12", history_dir=history)
    by = {u.contract.client: u for u in items}
    assert source == "este computador"
    assert by["Padaria Silva"].seconds == 100 * 60 and by["Padaria Silva"].count == 2 and by["Padaria Silva"].percent == 83
    assert by["Mercado Sol"].percent == 5
    table = hb.command("", book, history_dir=history, now=NOW)
    assert "dezembro de 2026" in table and "| Padaria Silva | 2h | 1h40 (83%) | 2 | 🟡 faltam 20 min |" in table
    assert "Loja Livre" not in table
    last = hb.command("anterior", book, history_dir=history, now=NOW)
    assert "novembro de 2026" in last and "1h30 (75%)" in last


def test_set_show_and_remove(setup):
    book, history = setup
    assert "**Loja Livre** não tem banco de horas" in hb.command("Loja Livre", book, history_dir=history, now=NOW)
    assert "Banco de **5h por mês** anotado para **Loja Livre**" in hb.command("Loja Livre 5h", book, history_dir=history)
    assert hb.client_contract(book, "Loja Livre").minutes == 300
    one = hb.command("Padaria Silva", book, history_dir=history, now=NOW)
    assert one.startswith("🟡 **Padaria Silva**: 1h40 de 2h") and "faltam **20 min**" in one
    assert "não tem mais banco de horas" in hb.command("Padaria Silva padrão", book, history_dir=history)
    assert hb.client_contract(book, "Padaria Silva") is None


def test_client_named_with_a_number_is_not_read_as_hours(tmp_path):
    book = NoteBook(tmp_path / "notas", author="ana")
    book.add("Loja 10 | horas contratadas: 4h")
    assert "Loja 10" in hb.command("Loja 10", book, history_dir=tmp_path / "c", now=NOW)
    assert hb.client_contract(book, "Loja 10").minutes == 240


def test_extra_seconds_count(setup):
    book, history = setup
    items, _ = hb.usage(book, "2026-12", history_dir=history, extra={"Padaria Silva": 30 * 60})
    assert next(u for u in items if u.contract.client == "Padaria Silva").percent == 108


def test_report_lines_and_client_line(setup):
    book, history = setup
    items, _ = hb.usage(book, "2026-12", history_dir=history)
    lines = hb.report_lines(items)
    assert lines[1].startswith("**Banco de horas:** Padaria Silva 1h40 de 2h (83%)")
    assert hb.report_lines([]) == []
    assert "1h40 de 2h neste mês (83%)" in hb.client_line(book, "Padaria Silva", "2026-12", history_dir=history)
    assert hb.client_line(book, "Loja Livre", "2026-12", history_dir=history) == ""


def test_watch_warns_once_per_mark(setup, tmp_path):
    book, history = setup
    watch = hb.Watch(tmp_path / "avisos.json")
    first = watch.run_due(book, 80, history_dir=history, now=NOW, clock=10_000)
    assert len(first) == 1 and "Padaria Silva já usou 83%" in first[0]
    assert watch.run_due(book, 80, history_dir=history, now=NOW, clock=10_100) == []  # menos de 1 h
    conversation(history, datetime(2026, 12, 5, 9), "padaria silva caiu a internet", 30)
    again = hb.Watch(tmp_path / "avisos.json").run_due(book, 80, history_dir=history, now=NOW, clock=20_000)
    assert len(again) == 1 and "estourou o banco de horas" in again[0]
    assert hb.Watch(tmp_path / "avisos.json").run_due(book, 80, history_dir=history, now=NOW, clock=30_000) == []
    assert hb.Watch(tmp_path / "x.json").run_due(book, 0, history_dir=history, now=NOW, clock=1) == []


def test_agent(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "anotado para **Padaria Silva**" in agent.invoke("/horas Padaria Silva 10h")
    assert "| Padaria Silva | 10h |" in agent.invoke("/horas")
    assert "Banco de horas:** 0 min de 10h" in agent.invoke("/cliente Padaria Silva")


def test_monthly_report_shows_the_bank(workdir, no_openai_key):
    now = datetime.now()
    conversation(workdir / "data" / "conversas", now.replace(day=1, hour=9, minute=0, second=0, microsecond=0),
                 "padaria silva sem sistema", 30)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent.invoke("/horas Padaria Silva 1h")
    assert "**Banco de horas:** Padaria Silva 30 min de 1h (50%)" in agent.invoke("/relatorio")


def test_team_time_from_the_app_db(app_db, tmp_path):
    """Com o banco do SupAux, soma os atendimentos de todos os analistas (só o tempo)."""
    book = NoteBook(tmp_path / "notas", author="ana")
    book.add("Padaria Silva | banco de horas: 2h")
    text = ("### Usuário — 02/12/2026 09:00:00\n\npadaria silva sem nota\n\n"
            "### SupAux — 02/12/2026 09:20:00\n\nok\n\n### Usuário — 02/12/2026 09:30:00\n\nobrigado")
    for analyst, stem in (("maria", "2026-12-02_090000"), ("joao", "2026-12-02_090001")):
        app_db.execute("INSERT INTO conversas (analista, stem, iniciada, texto) VALUES (%s, %s, %s, %s)",
                       (analyst, stem, datetime(2026, 12, 2, 9), text))
    app_db.execute("INSERT INTO conversas (analista, stem, iniciada, texto) VALUES (%s, %s, %s, %s)",
                   ("joao", "2026-11-30_090000", datetime(2026, 11, 30, 9), text))
    items, source = hb.usage(book, "2026-12", db=app_db)
    assert source == "equipe" and items[0].seconds == 60 * 60 and items[0].count == 2
