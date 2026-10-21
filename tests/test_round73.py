"""Rodada 73: lembretes recorrentes (todo dia, dias úteis, toda segunda...)."""
import json
from datetime import datetime
from pathlib import Path

import pytest

from core import reminders as r

ROOT = Path(__file__).resolve().parents[1]
MON = datetime(2026, 10, 19, 8, 0)  # segunda-feira, 8h


@pytest.mark.parametrize("text, expected", [
    ("todo dia 9:00 ver a fila", ("dia", 9, 0, "ver a fila")),
    ("todos os dias 7:15 café", ("dia", 7, 15, "café")),
    ("dias úteis 8:30 abrir chamados", ("util", 8, 30, "abrir chamados")),
    ("toda segunda 9:00 /relatorio semana enviar gestor@x.com", ("0", 9, 0, "/relatorio semana enviar gestor@x.com")),
    ("toda terça-feira 9:00 y", ("1", 9, 0, "y")),
    ("todas as sextas 17:00 backup", ("4", 17, 0, "backup")),
    ("todo domingo 10:00 z", ("6", 10, 0, "z")),
    ("30m retornar", None),
    ("toda segunda retornar", None),
])
def test_parse_repeat(text, expected):
    assert r.parse_repeat(text) == expected


def test_invalid_hour():
    with pytest.raises(ValueError):
        r.parse_repeat("todo dia 25:00 x")


def test_next_occurrence():
    assert r.next_occurrence("dia", 9, 0, MON) == datetime(2026, 10, 19, 9, 0)
    assert r.next_occurrence("dia", 7, 0, MON) == datetime(2026, 10, 20, 7, 0)
    fri_evening = datetime(2026, 10, 23, 18, 0)
    assert r.next_occurrence("util", 8, 30, fri_evening) == datetime(2026, 10, 26, 8, 30)  # pula o fim de semana
    assert r.next_occurrence("0", 9, 0, datetime(2026, 10, 19, 9, 0)) == datetime(2026, 10, 26, 9, 0)
    assert r.next_occurrence("6", 10, 0, MON) == datetime(2026, 10, 25, 10, 0)


def test_create_list_and_fire_reschedules(tmp_path):
    store = r.ReminderStore(tmp_path / "l.json")
    out = r.create(store, "toda segunda 9:00 enviar o relatório", MON)
    assert "🔁 Lembrete #1 **toda segunda às 09:00**" in out and "hoje às 09:00" in out
    assert "🔁 toda segunda" in r.report(store, "", MON)
    fired = store.pop_due(datetime(2026, 10, 19, 9, 1))
    assert [x.text for x in fired] == ["enviar o relatório"]
    left = store.pending()
    assert len(left) == 1 and left[0].due == datetime(2026, 10, 26, 9, 0) and left[0].repeat == "0"
    # app fechado por 3 semanas: toca uma vez só e vai para a próxima segunda
    fired = store.pop_due(datetime(2026, 11, 12, 10, 0))
    assert len(fired) == 1 and store.pending()[0].due == datetime(2026, 11, 16, 9, 0)
    assert "cancelado" in r.report(store, "cancelar 1", MON) and store.pending() == []


def test_one_shot_still_removed_and_old_file_format(tmp_path):
    path = tmp_path / "l.json"
    path.write_text(json.dumps([{"id": 1, "when": "2026-10-19T08:30:00", "text": "antigo"}]), encoding="utf-8")
    store = r.ReminderStore(path)
    assert store.pending()[0].repeat == ""  # arquivo de versões anteriores continua valendo
    assert [x.text for x in store.pop_due(MON.replace(hour=9))] == ["antigo"] and store.pending() == []


def test_agent_command(tmp_path, monkeypatch):
    from core import agent as agent_mod
    from core.config import AppSettings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "**dias úteis às 08:30**" in agent.invoke("/lembrar dias úteis 8:30 conferir a fila")


def test_docs():
    for doc in ("README.md", "CHANGELOG.md", "docs/manual/index.html"):
        assert "toda segunda" in (ROOT / doc).read_text(encoding="utf-8"), doc
