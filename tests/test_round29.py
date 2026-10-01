"""Conversa salva em HTML/Markdown (/salvar-conversa, Ctrl+S) e duração no /resumo."""
from datetime import datetime
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

import core.agent as agent_mod
from core import conversation_export as ce
from core.config import AppSettings
from core.summary import duration_text, offline_summary, with_duration

NOW = datetime(2026, 10, 1, 11, 0)


# --------------------------------- duração ----------------------------------- #
def test_duration_text():
    e = lambda stamp: (stamp, "Usuário", "x")  # noqa: E731
    assert duration_text([]) == ""
    assert duration_text([e("sem hora")]) == ""
    assert duration_text([e("01/10/2026 10:02:00"), e("01/10/2026 10:02:20")]) == \
        "menos de 1 min (10:02 → 10:02)"
    assert duration_text([e("01/10/2026 10:02:00"), e("01/10/2026 10:27:10")]) == \
        "25 min (10:02 → 10:27)"
    assert duration_text([e("01/10/2026 10:00:00"), e("01/10/2026 11:35:00")]) == \
        "1h35 (10:00 → 11:35)"
    assert duration_text([e("30/09/2026 23:50:00"), e("01/10/2026 00:10:00")]) == \
        "20 min (30/09 23:50 → 01/10 00:10)"


def test_offline_summary_and_llm_summary_show_duration():
    entries = [("01/10/2026 10:02:00", "Usuário", "erro"), ("01/10/2026 10:27:00", "SupAux", "ok")]
    assert "Duração: 25 min (10:02 → 10:27)." in offline_summary(entries).splitlines()[0]
    assert with_duration("## Problema", entries).endswith(
        "*Duração do atendimento: 25 min (10:02 → 10:27).*")
    assert with_duration("resumo", []) == "resumo"


def test_llm_summary_gets_duration(workdir, monkeypatch):
    import langchain_openai
    from tests.fake_llm import ScriptedChatModel

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    model = ScriptedChatModel(script=[AIMessage("## Problema relatado\n- x")])
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: model)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent.transcript += [("01/10/2026 10:00:00", "Usuário", "erro"),
                         ("01/10/2026 10:40:00", "SupAux", "resolvido")]
    reply = agent.invoke("/resumo")
    assert reply.startswith("## Problema relatado")
    assert "Duração do atendimento: 40 min (10:00 → 10:40)" in reply


# ------------------------------ Markdown → HTML ------------------------------ #
def test_markdown_to_html_basics():
    out = ce.markdown_to_html(
        "## Título\n**negrito** e *itálico* com `a<b`\n- item 1\n- item 2\n\n"
        "```sql\nSELECT 1 < 2;\n```\n| a | b |\n|---|:--|\n| 1 | x \\| y |")
    assert "<h3>Título</h3>" in out
    assert "<strong>negrito</strong>" in out and "<em>itálico</em>" in out
    assert "<code>a&lt;b</code>" in out
    assert "<ul><li>item 1</li><li>item 2</li></ul>" in out
    assert "<pre><code>SELECT 1 &lt; 2;</code></pre>" in out
    assert "<table><tr><th>a</th><th>b</th></tr><tr><td>1</td><td>x | y</td></tr></table>" in out


def test_markdown_to_html_never_passes_raw_html_or_js_links():
    out = ce.markdown_to_html('<script>alert(1)</script> [x](javascript:alert(1)) '
                              '[doc](https://wiki/a?b=1&c="2")')
    assert "<script>" not in out and "&lt;script&gt;" in out
    assert 'href="javascript' not in out
    assert '<a href="https://wiki/a?b=1&amp;c=&quot;2&quot;">doc</a>' in out


# --------------------------------- arquivo ----------------------------------- #
ENTRIES = [("01/10/2026 10:00:00", "Usuário", "cliente sem acesso"),
           ("01/10/2026 10:05:00", "SupAux", "Resetar a **senha**.")]


def test_save_html_and_md(tmp_path):
    html_path = ce.save(ENTRIES, "", NOW, tmp_path)
    assert html_path.name == "conversa_2026-10-01_110000.html"
    page = html_path.read_text(encoding="utf-8")
    assert page.startswith("<!doctype html>") and "<strong>senha</strong>" in page
    assert "Duração: 5 min (10:00 → 10:05)" in page
    again = ce.save(ENTRIES, "html", NOW, tmp_path)  # mesmo segundo: não sobrescreve
    assert again.name == "conversa_2026-10-01_110000_2.html"

    md = ce.save(ENTRIES, ".MD", NOW, tmp_path).read_text(encoding="utf-8")
    assert md.startswith("# Atendimento — SupAux")
    assert "### Usuário — 01/10/2026 10:00:00\n\ncliente sem acesso" in md

    with pytest.raises(ValueError, match="html"):
        ce.save(ENTRIES, "pdf", NOW, tmp_path)


def test_relevant_drops_own_commands():
    entries = ENTRIES + [("x", "Usuário", "/salvar-conversa md"), ("x", "SupAux", "💾 salva"),
                         ("x", "Usuário", "obrigado")]
    assert ce.relevant(entries) == ENTRIES + [("x", "Usuário", "obrigado")]


# ---------------------------------- comando ---------------------------------- #
def test_command_saves_conversation(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert agent.invoke("/salvar-conversa") == "Ainda não há conversa para salvar."
    agent.invoke("como emitir nota fiscal?")
    agent.invoke("/salvar-conversa")  # o 1º pedido (sem conversa) também sai do arquivo
    reply = agent.invoke("/salvar-conversa md")
    assert reply.startswith("💾 Conversa salva (2 mensagem(ns))")
    files = sorted((workdir / "data" / "exportacoes").iterdir())
    assert [f.suffix for f in files] == [".html", ".md"]
    md = files[1].read_text(encoding="utf-8")
    assert "como emitir nota fiscal?" in md and "/salvar-conversa" not in md
    assert agent.invoke("/salvar-conversa pdf").startswith("⚠ Formato `pdf`")


def test_command_documented_and_completed(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    catalog = agent.completion_catalog()
    assert "/salvar-conversa" in [c[0] for c in catalog.commands]
    assert [a[0] for a in catalog.args["/salvar-conversa"]] == ["html", "md"]
    root = Path(__file__).resolve().parents[1]
    assert "/salvar-conversa" in (root / "README.md").read_text(encoding="utf-8")


# ------------------------------------ GUI ------------------------------------ #
def test_ctrl_s_exports_html(tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QApplication, QFileDialog

    from gui.chat_window import ChatWindow
    from tests.test_gui import EchoAgent

    app = QApplication.instance() or QApplication([])
    window = ChatWindow(EchoAgent())
    try:
        window.add_message("pergunta <b>", "user")
        window.add_message("| a |\n|---|\n| 1 |", "bot")
        target = tmp_path / "conversa.html"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
        window.export_conversation()
        page = target.read_text(encoding="utf-8")
        assert "pergunta &lt;b&gt;" in page and "<table>" in page and "Usuário —" in page
        target_md = tmp_path / "conversa.md"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target_md), ""))
        window.export_conversation()
        assert target_md.read_text(encoding="utf-8").startswith("# Conversa SupAux")
    finally:
        window.shutdown()
        window.deleteLater()
        app.processEvents()
