import pytest

from rag.retrieval import BM25, KnowledgeBase, tokenize
from tests.conftest import openai_quota_error

VOCAB = ["login", "senha", "bloqueada", "nota", "fiscal", "sessões", "travadas", "backup"]


def fake_embed(text):
    text = text.lower()
    return [float(text.count(w)) + 0.01 for w in VOCAB]


def test_tokenize_removes_accents_and_stopwords():
    assert tokenize("Sessões TRAVADAS de usuário") == ["sessoes", "travadas", "usuario"]


def test_bm25_ranks_matching_document_first():
    scores = BM25([["nota", "fiscal"], ["login", "senha"]]).scores(["senha"])
    assert scores[1] > scores[0] == 0


def test_keyword_search_works_offline(workdir):
    kb = KnowledgeBase("data/knowledge_base")
    report = kb.reindex()
    assert report.files_total == 3 and report.chunks_total >= 3
    top = kb.search("erro 1045 conta bloqueada", k=1)[0]
    assert top.chunk.source == "manual_login.md" and top.method == "palavras-chave"
    assert kb.search("xyzzy inexistente") == []


def test_hybrid_search_and_embedding_cache(workdir):
    calls = []

    def embed_docs(texts):
        calls.extend(texts)
        return [fake_embed(t) for t in texts]

    kb = KnowledgeBase("data/knowledge_base", embed_docs, fake_embed, "fake")
    report = kb.reindex()
    assert kb.has_vectors and report.embedded_total == report.chunks_total
    assert kb.search("sessões travadas", k=1)[0].chunk.source == "scripts/sessoes.sql"
    assert kb.search("sessões travadas", k=1)[0].method == "híbrida"

    calls.clear()
    kb.reindex()
    assert calls == []  # nada mudou: nenhum texto é vetorizado de novo


def test_incremental_ingestion_detects_changes(workdir):
    kb = KnowledgeBase("data/knowledge_base")
    kb.reindex()
    (workdir / "data/knowledge_base/novo.md").write_text("Procedimento de backup completo.",
                                                         encoding="utf-8")
    (workdir / "data/knowledge_base/notas_versao.txt").unlink()
    report = kb.reindex()
    assert (report.files_updated, report.files_removed, report.files_total) == (1, 1, 3)
    assert kb.search("backup")[0].chunk.source == "novo.md"


def test_no_credit_falls_back_to_keywords(workdir):
    def broken(*_):
        raise openai_quota_error()

    kb = KnowledgeBase("data/knowledge_base", broken, broken, "fake")
    report = kb.reindex()
    assert "sem créditos" in report.embeddings_error
    results = kb.search("nota fiscal 539")
    assert results and results[0].method == "palavras-chave"


def test_unreadable_file_does_not_break_ingestion(workdir):
    (workdir / "data/knowledge_base/quebrado.pdf").write_bytes(b"isto nao e um pdf")
    report = KnowledgeBase("data/knowledge_base").reindex()
    assert report.files_total == 3
    assert any("quebrado.pdf" in e for e in report.errors)


@pytest.mark.parametrize("encoding", ["utf-8", "cp1252"])
def test_reads_windows_encodings(workdir, encoding):
    (workdir / "data/knowledge_base/acentos.txt").write_bytes(
        "Configuração de impressão fiscal".encode(encoding))
    kb = KnowledgeBase("data/knowledge_base")
    assert kb.search("configuracao impressao")[0].chunk.source == "acentos.txt"
