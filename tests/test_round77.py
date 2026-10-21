"""Rodada 77: meta de tempo por atendimento no /relatorio."""
from datetime import datetime
from pathlib import Path

from core import report
from tests.test_round65 import write
from tests.test_round68 import chat

ROOT = Path(__file__).resolve().parents[1]


def history(tmp_path):
    f = tmp_path / "conversas"
    for n, minutes in enumerate([10, 20, 25, 5], 1):
        write(f, f"2026-10-0{n}_090000.md", chat(f"0{n}/10/2026", minutes, f"pergunta {n}"))
    write(f, "2026-10-09_090000.md", "# só um cabeçalho\n")  # sem duração: fica fora da conta
    return f


def test_goal_line(tmp_path):
    paths = sorted(history(tmp_path).glob("*.md"))
    assert report.goal_line(paths, 20) == "3 de 4 (75%) em até 20 min"  # 20 min exatos contam
    assert report.goal_line(paths, 0) == ""
    assert report.goal_line([], 20) == ""


def test_reports_show_goal_only_when_set(tmp_path):
    folder = history(tmp_path)
    month = report.monthly_report("2026-10", folder, tmp_path / "f", tmp_path / "u", goal_minutes=15)
    assert "| Dentro da meta | 2 de 4 (50%) em até 15 min |" in month
    assert "Dentro da meta" not in report.monthly_report("2026-10", folder, tmp_path / "f", tmp_path / "u")
    week = report.weekly_report(report.week_days(datetime(2026, 10, 6)), folder, tmp_path / "f", goal_minutes=30)
    assert "| Dentro da meta | 4 de 4 (100%) em até 30 min |" in week


def test_agent_uses_setting(tmp_path, monkeypatch):
    from core import agent as agent_mod
    from core.config import AppSettings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    history(tmp_path / "data")
    assert AppSettings().attendance_goal_minutes == 0
    agent = agent_mod.build_agent(AppSettings(save_history=False, attendance_goal_minutes=20))
    assert "| Dentro da meta | 3 de 4 (75%) em até 20 min |" in agent.invoke("/relatorio 10/2026")
    dialog = (ROOT / "gui" / "settings_dialog.py").read_text(encoding="utf-8")
    assert "attendance_goal_minutes=self.goal.value()" in dialog


def test_docs():
    for doc in ("README.md", "CHANGELOG.md", "docs/manual/index.html"):
        assert "Meta de tempo por atendimento" in (ROOT / doc).read_text(encoding="utf-8"), doc
