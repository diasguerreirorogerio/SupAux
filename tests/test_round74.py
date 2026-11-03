"""Rodada 74: /cliente e /historico <termo> com o resumo de contato (primeira e última conversa)."""
from datetime import date
from pathlib import Path

from core.history import history_report
from tests.test_round65 import write
from tests.test_round67 import chat

ROOT = Path(__file__).resolve().parents[1]


def folder(tmp_path):
    f = tmp_path / "conversas"
    write(f, "2026-08-03_090000.md", chat(("03/08/2026 09:00:00", "03/08/2026 09:10:00"), "Padaria Sol primeira vez"))
    write(f, "2026-10-15_100000.md", chat(("15/10/2026 10:00:00", "15/10/2026 10:20:00"), "Padaria Sol travou"))
    write(f, "2026-10-18_100000.md", chat(("18/10/2026 10:00:00",), "Mercado Lua"))
    return f


def test_contact_summary(tmp_path):
    text = history_report(folder(tmp_path), "padaria sol", today=date(2026, 10, 21))
    assert "📇 **Contato:** 2 conversa(s) · primeira em 03/08/2026 · última em 15/10/2026 (há 6 dias)" in text
    one = history_report(folder(tmp_path), "mercado lua", today=date(2026, 10, 19))
    assert "📇 **Contato:** 1 conversa(s) · última em 18/10/2026 (ontem)" in one and "primeira em" not in one
    assert "(hoje)" in history_report(folder(tmp_path), "mercado lua", today=date(2026, 10, 18))
    assert "📇" not in history_report(folder(tmp_path))  # sem termo, sem resumo


def test_client_command(tmp_path, monkeypatch):
    from core import agent as agent_mod
    from core.config import AppSettings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    folder(tmp_path / "data")
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "📇 **Contato:** 2 conversa(s) · primeira em 03/08/2026" in agent.invoke("/cliente Padaria Sol")


def test_docs():
    for doc in ("README.md", "CHANGELOG.md", "docs/manual/index.html"):
        assert "último contato" in (ROOT / doc).read_text(encoding="utf-8"), doc
