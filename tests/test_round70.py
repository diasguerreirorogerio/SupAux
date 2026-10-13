"""Rodada 70: comparação com o período anterior no /relatorio (mês e semana)."""
import json
from datetime import datetime
from pathlib import Path

from core import report
from tests.test_round68 import chat
from tests.test_round65 import write

ROOT = Path(__file__).resolve().parents[1]


def votes(path: Path, *entries):
    path.write_text("\n".join(json.dumps({"quando": w, "pergunta": "x", "avaliacao": a}) for w, a in entries) + "\n",
                    encoding="utf-8")
    return path


def test_comparison_line_arrows():
    now = {"atendimentos": 12, "media": 14 * 60, "positivas": 80}
    before = {"atendimentos": 9, "media": 16 * 60, "positivas": 75}
    line = report.comparison_line(now, before, "setembro de 2026")
    assert line == ("**Comparado com setembro de 2026:** atendimentos 12 (▲ 3) · tempo médio 14 min (▼ 2 min) · "
                    "avaliações positivas 80% (▲ 5 pp)")
    same = report.comparison_line(now, dict(now), "x")
    assert "(= igual)" in same and "▲" not in same and "▼" not in same
    assert report.comparison_line(now, {"atendimentos": 0, "media": None, "positivas": None}, "x") == ""
    partial = report.comparison_line({"atendimentos": 2, "media": None, "positivas": None},
                                     {"atendimentos": 5, "media": 600, "positivas": 50}, "x")
    assert partial == "**Comparado com x:** atendimentos 2 (▼ 3)"


def test_monthly_compares_with_previous_month_including_january(tmp_path):
    folder = tmp_path / "conversas"
    write(folder, "2026-09-10_090000.md", chat("10/09/2026", 20, "a"))
    write(folder, "2026-10-01_090000.md", chat("01/10/2026", 10, "b"))
    write(folder, "2026-10-02_090000.md", chat("02/10/2026", 10, "c"))
    fb = votes(tmp_path / "f.jsonl", ("2026-09-10T09:30:00", "negativa"), ("2026-10-01T09:30:00", "positiva"))
    text = report.monthly_report("2026-10", folder, fb, tmp_path / "u")
    assert ("**Comparado com setembro de 2026:** atendimentos 2 (▲ 1) · tempo médio 10 min (▼ 10 min) · "
            "avaliações positivas 100% (▲ 100 pp)") in text
    write(folder, "2026-01-05_090000.md", chat("05/01/2026", 5, "d"))
    write(folder, "2025-12-05_090000.md", chat("05/12/2025", 5, "e"))
    assert "Comparado com dezembro de 2025:** atendimentos 1 (= igual)" in report.monthly_report(
        "2026-01", folder, fb, tmp_path / "u")
    assert "Comparado" not in report.monthly_report("2026-09", folder, fb, tmp_path / "u")  # agosto vazio


def test_weekly_compares_with_previous_week(tmp_path):
    folder = tmp_path / "conversas"
    write(folder, "2026-10-01_090000.md", chat("01/10/2026", 10, "a"))
    write(folder, "2026-10-08_090000.md", chat("08/10/2026", 10, "b"))
    write(folder, "2026-10-09_090000.md", chat("09/10/2026", 10, "c"))
    text = report.weekly_report(report.week_days(datetime(2026, 10, 13)), folder, tmp_path / "nada.jsonl")
    assert ("**Comparado com a semana anterior (30/09 a 06/10/2026):** atendimentos 2 (▲ 1) · "
            "tempo médio 10 min (= igual)") in text


def test_docs():
    for doc in ("README.md", "CHANGELOG.md", "docs/manual/index.html"):
        assert "período anterior" in (ROOT / doc).read_text(encoding="utf-8"), doc
