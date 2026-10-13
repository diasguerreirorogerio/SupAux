"""Rodada 68: clientes que mais tomaram tempo no /relatorio (e a coluna Cliente na planilha)."""
from pathlib import Path

from core import report
from tests.test_round65 import write

ROOT = Path(__file__).resolve().parents[1]
NAMES = ["Padaria Sol", "Padaria Sol Filial", "Mercado Lua"]


def chat(day, minutes, question, answer="resposta"):
    """Conversa com pergunta do atendente e resposta do SupAux, `minutes` de duração."""
    end = f"{9 + minutes // 60:02d}:{minutes % 60:02d}:00"
    return (f"# Atendimento SupAux — {day} 09:00\n\n### Usuário — {day} 09:00:00\n\n{question}\n\n"
            f"### SupAux — {day} {end}\n\n{answer}\n")


def history(tmp_path):
    folder = tmp_path / "conversas"
    write(folder, "2026-10-01_090000.md", chat("01/10/2026", 20, "padaria sol sem NF-e"))
    write(folder, "2026-10-02_090000.md", chat("02/10/2026", 25, "Padaria Sol Filial travou o caixa"))
    write(folder, "2026-10-03_090000.md", chat("03/10/2026", 10, "Padaria Sol de novo"))
    write(folder, "2026-10-04_090000.md", chat("04/10/2026", 5, "Mercado Lua"))
    # só a RESPOSTA cita o cliente: não conta para ele
    write(folder, "2026-10-05_090000.md", chat("05/10/2026", 29, "erro 539", "Veja a nota da Mercado Lua"))
    return folder


def test_client_of_uses_the_most_specific_name_and_only_the_analyst_text(tmp_path):
    folder = history(tmp_path)
    texts = {p.name: p.read_text(encoding="utf-8") for p in folder.glob("*.md")}
    assert report.client_of(texts["2026-10-02_090000.md"], NAMES) == "Padaria Sol Filial"
    assert report.client_of(texts["2026-10-01_090000.md"], NAMES) == "Padaria Sol"
    assert report.client_of(texts["2026-10-05_090000.md"], NAMES) == ""
    assert report.client_of(texts["2026-10-01_090000.md"], None) == ""


def test_top_clients_in_monthly_report(tmp_path):
    folder = history(tmp_path)
    text = report.monthly_report("2026-10", folder, feedback_file=tmp_path / "f", usage_file=tmp_path / "u",
                                 client_names=NAMES)
    assert ("**Clientes com mais tempo de atendimento:** Padaria Sol (30 min em 2 atendimento(s)), "
            "Padaria Sol Filial (25 min em 1 atendimento(s)), Mercado Lua (5 min em 1 atendimento(s))") in text
    plain = report.monthly_report("2026-10", folder, feedback_file=tmp_path / "f", usage_file=tmp_path / "u")
    assert "Clientes com mais tempo" not in plain


def test_spreadsheet_has_client_column(tmp_path):
    table = report.conversations_table("2026-10", history(tmp_path), tmp_path / "f", client_names=NAMES)
    assert table.columns[6] == "Cliente"
    assert [r[6] for r in table.rows] == ["Padaria Sol", "Padaria Sol Filial", "Padaria Sol", "Mercado Lua", ""]


def test_agent_uses_the_client_notes(tmp_path, monkeypatch):
    from core import agent as agent_mod
    from core.config import AppSettings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    history(tmp_path / "data")
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent.invoke("/nota Padaria Sol | usa NF-e")
    agent.invoke("/nota Mercado Lua | cliente novo")
    out = agent.invoke("/relatorio 10/2026")
    assert "Clientes com mais tempo de atendimento:** Padaria Sol (55 min em 3 atendimento(s))" in out


def test_docs():
    for doc in ("README.md", "CHANGELOG.md", "docs/manual/index.html"):
        assert "clientes com mais tempo" in (ROOT / doc).read_text(encoding="utf-8").lower(), doc
