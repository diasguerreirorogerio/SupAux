"""Rodada 75: /etiqueta marca a conversa; /relatorio conta por etiqueta e a planilha mostra."""
from pathlib import Path

from core import report
from tests.test_round65 import write

ROOT = Path(__file__).resolve().parents[1]


def tagged(day, minutes, *commands):
    parts = [f"# Atendimento SupAux — {day} 09:00\n", f"### Usuário — {day} 09:00:00\n\npergunta\n"]
    for i, cmd in enumerate(commands, 1):
        parts.append(f"### Usuário — {day} 09:{i:02d}:00\n\n{cmd}\n")
    parts.append(f"### SupAux — {day} 09:{minutes:02d}:00\n\nresposta\n")
    return "\n".join(parts)


def test_tags_from_messages():
    assert report.tags_from_messages(["oi", "/etiqueta Urgente #NF-e", "/etiqueta urgente, caixa"]) == \
        ["urgente", "nf-e", "caixa"]
    assert report.tags_from_messages(["/etiqueta urgente caixa", "/etiqueta remover urgente"]) == ["caixa"]
    assert report.tags_from_messages(["/etiquetas x", "texto /etiqueta y"]) == []


def test_report_and_spreadsheet(tmp_path):
    folder = tmp_path / "conversas"
    write(folder, "2026-10-01_090000.md", tagged("01/10/2026", 20, "/etiqueta urgente nf-e"))
    write(folder, "2026-10-02_090000.md", tagged("02/10/2026", 10, "/etiqueta urgente"))
    write(folder, "2026-10-03_090000.md", tagged("03/10/2026", 5, "/etiqueta caixa", "/etiqueta remover caixa"))
    text = report.monthly_report("2026-10", folder, tmp_path / "f", tmp_path / "u")
    assert "**Etiquetas:** urgente 2 (30 min), nf-e 1 (20 min)" in text and "caixa" not in text
    table = report.conversations_table("2026-10", folder, tmp_path / "f")
    assert table.columns[7] == "Etiquetas" and [r[7] for r in table.rows] == ["urgente, nf-e", "urgente", ""]
    assert "Etiquetas" not in report.monthly_report("2026-09", folder, tmp_path / "f", tmp_path / "u")


def test_agent_command(tmp_path, monkeypatch):
    from core import agent as agent_mod
    from core.config import AppSettings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    agent = agent_mod.build_agent(AppSettings(save_history=True))
    agent.invoke("o caixa não abre")
    assert "**urgente, caixa**" in agent.invoke("/etiqueta urgente caixa")
    assert "**caixa**" in agent.invoke("/etiqueta remover urgente")
    assert "**caixa**" in agent.invoke("/etiqueta")
    saved = next((tmp_path / "data" / "conversas").glob("*.md")).read_text(encoding="utf-8")
    assert report.tags_of(saved) == ["caixa"]  # o histórico guarda as etiquetas
    off = agent_mod.build_agent(AppSettings(save_history=False))
    assert "histórico está desligado" in off.invoke("/etiqueta x")


def test_docs():
    for doc in ("README.md", "CHANGELOG.md", "docs/manual/index.html"):
        assert "/etiqueta urgente" in (ROOT / doc).read_text(encoding="utf-8"), doc
