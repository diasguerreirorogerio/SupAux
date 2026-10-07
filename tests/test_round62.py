"""Rodada 62: relatório mensal da base de conhecimento (/relatorio-base) e registro de uso."""
import json
from datetime import datetime
from pathlib import Path

import pytest

from core import kb_usage

ROOT = Path(__file__).resolve().parents[1]


def entry(when, question, sources):
    return {"quando": when, "pergunta": question, "fontes": sources}


def vote(when, question, good):
    return {"quando": when, "pergunta": question, "avaliacao": "positiva" if good else "negativa"}


USAGE = [
    entry("2026-10-01T09:00:00", "Rejeição 539", ["manual_nfe.pdf", "notas.md"]),
    entry("2026-10-01T10:00:00", "certificado vencido", ["manual_nfe.pdf"]),
    entry("2026-10-02T11:00:00", "Erro  no caixa", ["equipe:caixa.md"]),
    entry("2026-10-03T12:00:00", "impressora fiscal travou", []),
    entry("2026-10-04T12:00:00", "impressora fiscal travou", []),
    entry("2026-09-20T12:00:00", "mês passado", ["antigo.md"]),
]
FEEDBACK = [
    vote("2026-10-01T09:05:00", "rejeição 539", True),     # mesma pergunta (sem diferenciar maiúsculas)
    vote("2026-10-01T10:02:00", "certificado vencido", False),
    vote("2026-10-02T11:01:00", "erro no caixa", False),   # espaços normalizados
    vote("2026-10-05T11:01:00", "erro no caixa", True),    # outro dia: não liga com o uso de 02/10
]
INDEXED = ["manual_nfe.pdf", "notas.md", "equipe:caixa.md", "nunca.md", "esquecido.pdf"]


def test_record_and_load_roundtrip(tmp_path):
    path = tmp_path / "uso.jsonl"
    kb_usage.record("  Rejeição   539 ", ["a.md", "a.md", "", "b.md"], path, datetime(2026, 10, 1, 9))
    kb_usage.record("", ["x"], path)  # sem pergunta: nada
    kb_usage.record("sem resultado", [], path, datetime(2026, 10, 1, 10))
    path.open("a", encoding="utf-8").write("linha quebrada\n")
    loaded = kb_usage.load(path)
    assert loaded == [entry("2026-10-01T09:00:00", "Rejeição 539", ["a.md", "b.md"]),
                      entry("2026-10-01T10:00:00", "sem resultado", [])]


def test_purge_old_follows_retention(tmp_path):
    path = tmp_path / "uso.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in USAGE), encoding="utf-8")
    assert kb_usage.purge_old(0, path) == 0
    assert kb_usage.purge_old(10, path, now=datetime(2026, 10, 7)) == 1  # só o de setembro
    assert len(kb_usage.load(path)) == 5


def test_document_stats_links_votes_by_question_and_day():
    stats = kb_usage.document_stats("2026-10", USAGE, FEEDBACK)
    assert stats["manual_nfe.pdf"] == {"usos": 2, "positivas": 1, "negativas": 1, "ultimo": "2026-10-01T10:00:00"}
    assert stats["equipe:caixa.md"]["negativas"] == 1 and stats["equipe:caixa.md"]["positivas"] == 0
    assert "antigo.md" not in stats
    assert kb_usage.unanswered("2026-10", USAGE) == {"impressora fiscal travou": 2}


def test_report_sections():
    text = kb_usage.report("2026-10", "outubro de 2026", INDEXED, USAGE, FEEDBACK, gaps=[object()])
    assert "Perguntas respondidas com a base | 3 de 5" in text
    assert "Documentos na base | 5 (3 usados no mês)" in text
    assert "👍 2 · 👎 2 (50% positivas)" in text and "Lacunas abertas | 1" in text
    assert text.index("| manual_nfe.pdf | 2 | 1 | 1 |") < text.index("| 👥 caixa.md | 1 | 0 | 1 |")
    assert "Mais 👎 que 👍:** 👥 caixa.md" in text
    assert "- impressora fiscal travou (2×)" in text
    assert "Nunca usados no mês (2):** esquecido.pdf, nunca.md" in text
    assert "/relatorio-base [mês] xlsx" in text
    assert "Nada registrado" in kb_usage.report("2025-01", "janeiro de 2025", INDEXED, USAGE, FEEDBACK)


def test_table_has_every_document():
    result = kb_usage.table("2026-10", INDEXED, USAGE, FEEDBACK)
    names = [r[0] for r in result.rows]
    assert names[0] == "manual_nfe.pdf" and set(names) == {"manual_nfe.pdf", "notas.md", "👥 caixa.md",
                                                           "nunca.md", "esquecido.pdf"}
    assert result.rows[0][1:5] == (2, 1, 1, "2026-10-01 10:00")
    assert result.columns[0] == "Documento"


def test_agent_records_offline_answers_and_reports(tmp_path, monkeypatch):
    from core import agent as agent_mod
    from core.config import AppSettings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    kb = tmp_path / "data" / "knowledge_base"
    kb.mkdir(parents=True)
    (kb / "nfe.md").write_text("# Rejeição 539\nDuplicidade de NF-e: consulte o protocolo.", encoding="utf-8")
    (kb / "caixa.md").write_text("# Caixa\nFechamento do caixa diário.", encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings(save_history=False, knowledge_base_dir=str(kb)))
    agent.warmup()
    agent.invoke("rejeição 539 duplicidade")
    agent.invoke("zzz qwerty inexistente")
    usage = kb_usage.load()
    assert usage[0]["fontes"] and usage[0]["fontes"][0].endswith("nfe.md")
    assert usage[-1]["fontes"] == []
    month = f"{datetime.now():%Y-%m}"
    out = agent.invoke("/relatorio-base")
    assert "Base de conhecimento —" in out and "nfe.md" in out and "zzz qwerty inexistente" in out
    out = agent.invoke(f"/relatorio-base {month[5:]}/{month[:4]} csv")
    saved = list((tmp_path / "data" / "exportacoes").glob("*.csv"))
    assert "Planilha salva" in out and len(saved) == 1
    assert "Documento;Usos no mês" in saved[0].read_text(encoding="utf-8-sig")
    assert "/relatorio-base" in agent.command_names()


def test_llm_tool_records_once_per_question(tmp_path, monkeypatch):
    """Com IA: as buscas da ferramenta somam os documentos e gravam UM registro por pergunta."""
    pytest.importorskip("langchain_core")
    from core import agent as agent_mod
    from core.config import AppSettings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    agent = agent_mod.build_agent(AppSettings(save_history=False))

    class R:
        def __init__(self, source):
            self.chunk = type("C", (), {"source": source, "text": "t"})()

        def citation(self):
            return self.chunk.source

    monkeypatch.setattr(agent.kb, "search", lambda q, k=5: [R("a.md"), R("b.md")] if q == "um" else [R("c.md")])
    monkeypatch.setattr(agent_mod, "format_results", lambda results: "trechos")
    tool = next(t for t in agent._build_tools() if t.name == "buscar_base_conhecimento")

    def fake_llm(text, images=None):
        if "rejeição" in text:  # nesta a IA consulta a base duas vezes
            tool.invoke({"consulta": "um"})
            tool.invoke({"consulta": "dois"})
        return "resposta"

    monkeypatch.setattr(agent_mod.HybridAgent, "llm_available", property(lambda self: True))
    monkeypatch.setattr(agent, "_invoke_llm", fake_llm)
    monkeypatch.setattr(agent, "_license", lambda: type("S", (), {"allowed": True})())
    agent.invoke("como resolver a rejeição?")
    agent.invoke("pergunta sem busca")  # a IA respondeu sem consultar a base: não conta
    assert kb_usage.load() == [{"quando": kb_usage.load()[0]["quando"], "pergunta": "como resolver a rejeição?",
                                "fontes": ["a.md", "b.md", "c.md"]}]


def test_docs_mention_the_report():
    for doc in ("README.md", "docs/manual/index.html", "CHANGELOG.md"):
        assert "/relatorio-base" in (ROOT / doc).read_text(encoding="utf-8"), doc
