"""Rodada 65: tempo de atendimento no /relatorio e no /hoje (sem contar pausas longas)."""
from datetime import datetime
from pathlib import Path

from core import report

ROOT = Path(__file__).resolve().parents[1]


def conversation(*stamps, who=("Usuário", "SupAux")):
    parts = ["# Atendimento SupAux — 07/10/2026 09:00\n"]
    for i, stamp in enumerate(stamps):
        parts.append(f"### {who[i % 2]} — {stamp}\n\nmensagem {i}\n")
    return "\n".join(parts)


def test_active_seconds_skips_long_pauses():
    text = conversation("07/10/2026 09:00:00", "07/10/2026 09:02:00", "07/10/2026 09:10:00",
                        "07/10/2026 15:00:00", "07/10/2026 15:05:00")
    assert report.active_seconds(text) == (10 + 5) * 60  # o buraco de quase 6 h fica de fora
    assert report.active_seconds(conversation("07/10/2026 09:00:00")) == 0
    assert report.active_seconds("sem cabeçalhos") == 0
    assert report.active_seconds(conversation("07/10/2026 09:00:00", "99/99/2026 09:01:00")) == 0


def test_describe_time():
    assert report.describe_time(0) == "0 min" and report.describe_time(29 * 60 + 40) == "30 min"
    assert report.describe_time(3 * 3600 + 5 * 60) == "3 h 05 min"


def write(folder: Path, name: str, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")
    return folder / name


def test_monthly_and_today_reports(tmp_path):
    folder = tmp_path / "conversas"
    write(folder, "2026-10-07_090000.md", conversation("07/10/2026 09:00:00", "07/10/2026 09:10:00"))
    write(folder, "2026-10-07_100000.md", conversation("07/10/2026 10:00:00", "07/10/2026 10:30:00"))
    write(folder, "2026-10-08_090000.md", conversation("08/10/2026 09:00:00", "08/10/2026 09:20:00"))
    write(folder, "2026-10-08_120000.md", conversation("08/10/2026 12:00:00"))  # uma mensagem: sem duração
    month = report.monthly_report("2026-10", folder, feedback_file=tmp_path / "f.jsonl",
                                  usage_file=tmp_path / "u.json")
    assert "| Tempo de atendimento | 1 h 00 min no total · média 20 min · mediana 20 min · mais longo 30 min |" in month
    today = report.today_report(datetime(2026, 10, 7, 18), folder, feedback_file=tmp_path / "f.jsonl")
    assert "**Tempo de atendimento:** 40 min no total · média 20 min · mediana 20 min · mais longo 30 min" in today
    empty = report.today_report(datetime(2026, 10, 9, 18), folder, feedback_file=tmp_path / "f.jsonl")
    assert "**Tempo de atendimento:** nenhum medido" in empty


def test_history_written_by_the_agent_is_measured(tmp_path, monkeypatch):
    from core import agent as agent_mod
    from core.config import AppSettings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    agent = agent_mod.build_agent(AppSettings(save_history=True))
    agent.invoke("primeira pergunta")
    agent.invoke("segunda pergunta")
    files = list((tmp_path / "data" / "conversas").glob("*.md"))
    assert len(files) == 1
    text = files[0].read_text(encoding="utf-8")
    assert len(report._STAMP.findall(text)) == 4  # 2 perguntas + 2 respostas, todas com horário
    assert report.active_seconds(text) >= 0


def test_docs():
    for doc in ("README.md", "CHANGELOG.md", "docs/manual/index.html"):
        assert "tempo de atendimento" in (ROOT / doc).read_text(encoding="utf-8").lower(), doc
