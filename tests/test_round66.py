"""Rodada 66: /relatorio [mês] xlsx|csv — planilha com um atendimento por linha."""
import json
from pathlib import Path

from core import report
from tests.test_round65 import conversation, write

ROOT = Path(__file__).resolve().parents[1]


def history(tmp_path: Path) -> Path:
    folder = tmp_path / "conversas"
    write(folder, "2026-10-07_090000.md", conversation("07/10/2026 09:00:00", "07/10/2026 09:12:00",
                                                       "07/10/2026 09:15:00", "07/10/2026 09:18:00"))
    write(folder, "2026-10-08_140000.md", conversation("08/10/2026 14:00:00", "08/10/2026 14:01:00"))
    write(folder, "2026-09-30_100000.md", conversation("30/09/2026 10:00:00", "30/09/2026 10:05:00"))
    return folder


def test_table_rows_and_votes(tmp_path):
    folder = history(tmp_path)
    feedback = tmp_path / "f.jsonl"
    feedback.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in [
        {"quando": "2026-10-07T09:13:00", "pergunta": "Mensagem 0", "avaliacao": "positiva"},
        {"quando": "2026-10-07T09:19:00", "pergunta": "mensagem 2", "avaliacao": "negativa"},
        {"quando": "2026-10-09T09:00:00", "pergunta": "mensagem 0", "avaliacao": "negativa"},  # outro dia
    ]) + "\n", encoding="utf-8")
    table = report.conversations_table("2026-10", folder, feedback)
    assert table.columns[:4] == ["Data", "Início", "Minutos", "Perguntas"]
    assert table.rows == [
        ("07/10/2026", "09:00", 18.0, 2, 1, 1, "", "", "mensagem 0", "2026-10-07_090000.md"),
        ("08/10/2026", "14:00", 1.0, 1, 0, 0, "", "", "mensagem 0", "2026-10-08_140000.md"),
    ]
    assert report.conversations_table("2026-11", folder, feedback).rows == []


def test_agent_command_saves_spreadsheet(tmp_path, monkeypatch):
    from core import agent as agent_mod
    from core.config import AppSettings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    history(tmp_path / "data")
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    plain = agent.invoke("/relatorio 10/2026")
    assert "Tempo de atendimento" in plain and "/relatorio [mês] xlsx" in plain
    out = agent.invoke("/relatorio 10/2026 csv")
    saved = list((tmp_path / "data" / "exportacoes").glob("*.csv"))
    assert "Planilha com 2 atendimento(s)" in out and len(saved) == 1
    content = saved[0].read_text(encoding="utf-8-sig")
    assert content.splitlines()[0].startswith("Data;Início;Minutos;Perguntas")
    assert "07/10/2026;09:00" in content
    out = agent.invoke("/relatorio 10/2026 xlsx")
    import openpyxl

    book = openpyxl.load_workbook(next((tmp_path / "data" / "exportacoes").glob("*.xlsx")))
    rows = list(book.active.iter_rows(values_only=True))
    assert rows[0][:4] == ("Data", "Início", "Minutos", "Perguntas") and len(rows) == 3
    out = agent.invoke("/relatorio 11/2026 xlsx")
    assert "Sem atendimentos" in out or "Nada registrado" in out
    assert len(list((tmp_path / "data" / "exportacoes").glob("*.xlsx"))) == 1  # o vazio não gera arquivo


def test_docs():
    for doc in ("README.md", "CHANGELOG.md", "docs/manual/index.html"):
        assert "/relatorio anterior xlsx" in (ROOT / doc).read_text(encoding="utf-8"), doc
