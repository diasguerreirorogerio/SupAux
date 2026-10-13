"""Rodada 69: /relatorio semana (últimos 7 dias) e semana anterior."""
import json
from datetime import datetime
from pathlib import Path

from core import report
from tests.test_round68 import NAMES, chat
from tests.test_round65 import write

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 10, 13, 18, 0)


def test_week_days():
    assert report.week_days(NOW) == ["2026-10-07", "2026-10-08", "2026-10-09", "2026-10-10",
                                     "2026-10-11", "2026-10-12", "2026-10-13"]
    assert report.week_days(NOW, 1)[0] == "2026-09-30" and report.week_days(NOW, 1)[-1] == "2026-10-06"


def history(tmp_path):
    folder = tmp_path / "conversas"
    write(folder, "2026-10-06_090000.md", chat("06/10/2026", 25, "Mercado Lua semana passada"))
    write(folder, "2026-10-07_090000.md", chat("07/10/2026", 20, "Padaria Sol sem NF-e"))
    write(folder, "2026-10-13_090000.md", chat("13/10/2026", 10, "padaria sol de novo"))
    return folder


def test_weekly_report_uses_only_the_7_days(tmp_path):
    folder = history(tmp_path)
    feedback = tmp_path / "f.jsonl"
    feedback.write_text("\n".join(json.dumps(e) for e in [
        {"quando": "2026-10-08T10:00:00", "pergunta": "x", "avaliacao": "positiva"},
        {"quando": "2026-10-01T10:00:00", "pergunta": "y", "avaliacao": "negativa"},  # fora da semana
    ]) + "\n", encoding="utf-8")
    text = report.weekly_report(report.week_days(NOW), folder, feedback, client_names=NAMES)
    assert text.startswith("## Relatório de semana de 07/10 a 13/10/2026")
    assert "| Atendimentos (conversas) | 2 em 2 dia(s) |" in text
    assert "30 min no total" in text and "👍 1 · 👎 0" in text
    assert "Uso da IA" not in text  # tokens são contados por mês
    assert "Padaria Sol (30 min em 2 atendimento(s))" in text and "Mercado Lua" not in text
    before = report.weekly_report(report.week_days(NOW, 1), folder, feedback, client_names=NAMES)
    assert "semana de 30/09 a 06/10/2026" in before and "Mercado Lua (25 min" in before
    assert "Nada registrado em **semana de" in report.weekly_report(report.week_days(NOW, 3), folder, feedback)


def test_agent_week_command_and_spreadsheet(tmp_path, monkeypatch):
    from core import agent as agent_mod
    from core.config import AppSettings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    today = datetime.now()
    day = today.strftime("%d/%m/%Y")
    write(tmp_path / "data" / "conversas", f"{today:%Y-%m-%d}_090000.md", chat(day, 15, "pergunta de hoje"))
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    out = agent.invoke("/relatorio semana")
    assert "## Relatório de semana de" in out and "15 min no total" in out and "/relatorio semana xlsx" in out
    out = agent.invoke("/relatorio semana csv")
    saved = list((tmp_path / "data" / "exportacoes").glob("*.csv"))
    assert "Planilha com 1 atendimento(s)" in out and len(saved) == 1
    assert "Nada registrado" in agent.invoke("/relatorio semana anterior")
    assert "ou `semana`" in agent.invoke("/relatorio xyz")


def test_docs():
    for doc in ("README.md", "CHANGELOG.md", "docs/manual/index.html"):
        assert "/relatorio semana" in (ROOT / doc).read_text(encoding="utf-8"), doc
