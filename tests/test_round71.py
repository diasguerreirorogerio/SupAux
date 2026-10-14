"""Rodada 71: horários e dias da semana com mais movimento no /relatorio."""
from datetime import datetime
from pathlib import Path

from core import report
from tests.test_round68 import chat
from tests.test_round65 import write

ROOT = Path(__file__).resolve().parents[1]


def test_busiest_lines():
    names = ["2026-10-05_091500.md", "2026-10-05_093000.md", "2026-10-06_094500.md",  # seg, seg, ter às 9h
             "2026-10-06_140000.md", "2026-10-07_140500.md", "2026-10-12_160000.md",  # ter, qua 14h; seg 16h
             "anotacao.md"]
    lines = report.busiest_lines([Path(n) for n in names])
    assert lines[0] == "**Horários de mais movimento:** 9h–10h (3), 14h–15h (2), 16h–17h (1)"
    assert lines[1] == "**Atendimentos por dia da semana:** **seg 3** · ter 2 · qua 1"
    assert report.busiest_lines([Path("2026-10-05_091500.md"), Path("2026-10-06_100000.md")]) == []
    tie = report.busiest_lines([Path(n) for n in ("2026-10-05_090000.md", "2026-10-06_090000.md",
                                                 "2026-10-11_100000.md")])
    assert tie[1] == "**Atendimentos por dia da semana:** **seg 1** · **ter 1** · **dom 1**"


def test_reports_show_it(tmp_path):
    folder = tmp_path / "conversas"
    for name, day in [("2026-10-07_090000.md", "07/10/2026"), ("2026-10-08_093000.md", "08/10/2026"),
                      ("2026-10-08_150000.md", "08/10/2026")]:
        write(folder, name, chat(day, 10, "pergunta"))
    month = report.monthly_report("2026-10", folder, tmp_path / "f", tmp_path / "u")
    assert "**Horários de mais movimento:** 9h–10h (2), 15h–16h (1)" in month
    assert "**Atendimentos por dia da semana:** qua 1 · **qui 2**" in month
    week = report.weekly_report(report.week_days(datetime(2026, 10, 13)), folder, tmp_path / "f")
    assert "Horários de mais movimento" in week


def test_docs():
    for doc in ("README.md", "CHANGELOG.md", "docs/manual/index.html"):
        assert "mais movimento" in (ROOT / doc).read_text(encoding="utf-8"), doc
