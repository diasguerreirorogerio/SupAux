"""Rodada 76: /historico com período (hoje, ontem, semana, mês, desde dd/mm[/aaaa])."""
from datetime import date
from pathlib import Path

from core.history import history_report, parse_period
from tests.test_round65 import write
from tests.test_round67 import chat

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 10, 21)


def test_parse_period():
    assert parse_period("padaria sol semana", TODAY) == ("padaria sol", date(2026, 10, 15), TODAY, "últimos 7 dias")
    assert parse_period("hoje", TODAY) == ("", TODAY, TODAY, "hoje")
    assert parse_period("ontem", TODAY)[1:3] == (date(2026, 10, 20), date(2026, 10, 20))
    assert parse_period("mês", TODAY)[1] == date(2026, 10, 1) and parse_period("mes", TODAY)[3] == "este mês"
    assert parse_period("nf-e desde 05/10", TODAY) == ("nf-e", date(2026, 10, 5), TODAY, "desde 05/10/2026")
    assert parse_period("desde 20/12", date(2027, 1, 10))[1] == date(2026, 12, 20)  # ano passado
    assert parse_period("desde 01/03/2025", TODAY)[1] == date(2025, 3, 1)
    assert parse_period("desde 31/02", TODAY) == ("desde 31/02", None, None, "")  # data inválida: vira termo
    assert parse_period("semanal", TODAY) == ("semanal", None, None, "")
    assert parse_period("certificado", TODAY) == ("certificado", None, None, "")


def history(tmp_path):
    f = tmp_path / "conversas"
    write(f, "2026-09-30_090000.md", chat(("30/09/2026 09:00:00", "30/09/2026 09:10:00"), "Padaria Sol setembro"))
    write(f, "2026-10-14_090000.md", chat(("14/10/2026 09:00:00", "14/10/2026 09:15:00"), "Padaria Sol outubro"))
    write(f, "2026-10-20_090000.md", chat(("20/10/2026 09:00:00", "20/10/2026 09:05:00"), "Mercado Lua ontem"))
    write(f, "2026-10-21_090000.md", chat(("21/10/2026 09:00:00", "21/10/2026 09:20:00"), "Padaria Sol hoje"))
    return f


def test_period_only(tmp_path):
    week = history_report(history(tmp_path), "semana", today=TODAY)
    assert week.startswith("**Conversas de últimos 7 dias**")
    assert "Mercado Lua ontem" in week and "Padaria Sol hoje" in week and "outubro" not in week
    assert "⏱ **Tempo de atendimento em últimos 7 dias:** 25 min em 2 conversa(s)." in week
    assert "1 conversa(s)" in history_report(history(tmp_path), "ontem", today=TODAY)
    assert "Nenhuma conversa em **hoje**." == history_report(history(tmp_path), "hoje", today=date(2026, 10, 25))


def test_term_with_period(tmp_path):
    text = history_report(history(tmp_path), "padaria sol mês", today=TODAY)
    assert text.startswith("**Conversas que mencionam “padaria sol” (este mês)**")
    assert "Padaria Sol hoje" in text and "Padaria Sol outubro" in text and "setembro" not in text
    assert "35 min em 2 conversa(s)" in text
    since = history_report(history(tmp_path), "padaria sol desde 01/09", today=TODAY)
    assert "45 min em 3 conversa(s)" in since and "primeira em 30/09/2026" in since
    assert "Nenhuma conversa anterior menciona **mercado lua** em **hoje**." == history_report(
        history(tmp_path), "mercado lua hoje", today=TODAY)


def test_agent(tmp_path, monkeypatch):
    from core import agent as agent_mod
    from core.config import AppSettings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    history(tmp_path / "data")
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "desde 01/09/2026" in agent.invoke("/historico padaria sol desde 01/09/2026")


def test_docs():
    for doc in ("README.md", "CHANGELOG.md", "docs/manual/index.html"):
        assert "/historico padaria sol semana" in (ROOT / doc).read_text(encoding="utf-8"), doc
