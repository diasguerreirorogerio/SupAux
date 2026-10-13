"""Rodada 67: duração de cada conversa no /historico e tempo total por cliente no /cliente."""
from pathlib import Path

from core.history import MAX_RESULTS, history_report
from tests.test_round65 import conversation, write

ROOT = Path(__file__).resolve().parents[1]


def chat(stamps, text):
    return conversation(*stamps).replace("mensagem 0", text, 1)


def test_duration_column_and_total_for_a_term(tmp_path):
    folder = tmp_path / "conversas"
    write(folder, "2026-10-01_090000.md", chat(("01/10/2026 09:00:00", "01/10/2026 09:25:00"), "Padaria Sol sem NF"))
    write(folder, "2026-10-05_100000.md", chat(("05/10/2026 10:00:00", "05/10/2026 10:20:00", "05/10/2026 10:40:00"), "padaria sol de novo"))
    write(folder, "2026-10-06_110000.md", chat(("06/10/2026 11:00:00",), "Mercado Lua"))
    full = history_report(folder)
    assert "| Quando | Duração | Primeira pergunta |" in full
    assert "| 25 min | Padaria Sol sem NF |" in full and "| — | Mercado Lua |" in full
    assert "Tempo de atendimento com" not in full  # sem termo, sem total
    client = history_report(folder, "padaria sol")
    assert "**Tempo de atendimento com “padaria sol”:** 1 h 05 min em 2 conversa(s)." in client
    assert "Mercado Lua" not in client


def test_total_counts_every_match_beyond_the_list_limit(tmp_path):
    folder = tmp_path / "conversas"
    for day in range(1, MAX_RESULTS + 4):
        write(folder, f"2026-10-{day:02d}_090000.md",
              chat((f"{day:02d}/10/2026 09:00:00", f"{day:02d}/10/2026 09:10:00"), "cliente Alfa"))
    text = history_report(folder, "alfa")
    n = MAX_RESULTS + 3
    assert f"{n * 10 // 60} h {n * 10 % 60:02d} min em {n} conversa(s) (mostrando as {MAX_RESULTS} mais recentes)" in text
    assert text.count("| 10 min |") == MAX_RESULTS


def test_client_command_shows_time(tmp_path, monkeypatch):
    from core import agent as agent_mod
    from core.config import AppSettings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    write(tmp_path / "data" / "conversas", "2026-10-01_090000.md",
          chat(("01/10/2026 09:00:00", "01/10/2026 09:30:00"), "Padaria Sol travou"))
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    out = agent.invoke("/cliente Padaria Sol")
    assert "Tempo de atendimento com “Padaria Sol”:** 30 min em 1 conversa(s)" in out


def test_docs():
    for doc in ("README.md", "CHANGELOG.md", "docs/manual/index.html"):
        assert "tempo total" in (ROOT / doc).read_text(encoding="utf-8").lower(), doc
