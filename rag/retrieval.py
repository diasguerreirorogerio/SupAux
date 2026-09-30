"""Busca na base de conhecimento.

Híbrida quando possível:
- BM25 (palavras-chave) — sempre disponível, 100% local, sem custo.
- Similaridade de cosseno sobre embeddings da OpenAI — quando há vetores
  gerados e a consulta consegue ser vetorizada (chave válida + crédito).
Os dois rankings são combinados por Reciprocal Rank Fusion (RRF).
"""
from __future__ import annotations

import logging
import math
import re
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Callable

from rag.ingestion import (
    TEAM_PREFIX, Chunk, IngestionReport, describe_error, ingest, load_chunks, load_embeddings,
)

log = logging.getLogger(__name__)

STOPWORDS = set("""
a o e é de do da dos das em no na nos nas um uma uns umas para por com sem que se
ao aos à às ou como mais menos muito pelo pela pelos pelas seu sua seus suas meu minha
isso este esta esse essa isto aquilo ele ela eles elas eu voce nao sim ja tem ter
qual quais quando onde porque pois entao sobre entre ate apos the of and to in is
""".split())

RRF_K = 60
VECTOR_RETRY_AFTER_S = 300  # após falha (rede/crédito), tenta vetores de novo em 5 min


def tokenize(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return [_singular(t) for t in re.findall(r"[a-z0-9_]+", text)
            if len(t) > 1 and t not in STOPWORDS]


# Plural -> singular (português, sem acentos). Aplicado à consulta e aos documentos,
# então "licenças" encontra "licença" e "sessões" encontra "sessão".
_PLURAL_RULES = (("oes", "ao"), ("aes", "ao"), ("ais", "al"), ("eis", "el"), ("ois", "ol"),
                 ("ns", "m"), ("res", "r"), ("zes", "z"))


def _singular(token: str) -> str:
    # identificadores técnicos (bloqueado_ate, erro1045) ficam como estão
    if len(token) <= 3 or "_" in token or any(c.isdigit() for c in token):
        return token
    for suffix, replacement in _PLURAL_RULES:
        if token.endswith(suffix):
            return token[: -len(suffix)] + replacement
    if token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.tfs = [Counter(d) for d in docs]
        self.lengths = [len(d) for d in docs]
        self.avgdl = (sum(self.lengths) / len(docs)) if docs else 0.0
        df = Counter(term for d in docs for term in set(d))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        out = []
        for tf, dl in zip(self.tfs, self.lengths):
            s = 0.0
            for term in query:
                f = tf.get(term)
                if f:
                    norm = f + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1))
                    s += self.idf[term] * f * (self.k1 + 1) / norm
            out.append(s)
        return out


def display_source(source: str) -> str:
    """'equipe:manual.pdf' -> '👥 manual.pdf' (documento da base da equipe)."""
    return "👥 " + source[len(TEAM_PREFIX):] if source.startswith(TEAM_PREFIX) else source


@dataclass
class SearchResult:
    chunk: Chunk
    score: float
    method: str  # "híbrida", "palavras-chave" ou "semântica"

    def citation(self) -> str:
        name = display_source(self.chunk.source)
        if not self.chunk.page:
            return name
        unit = "aba" if self.chunk.source.lower().endswith(".xlsx") else "p."
        return f"{name} ({unit} {self.chunk.page})"


class KnowledgeBase:
    """Índice em memória. Use sempre a partir de uma única thread (a do worker)."""

    def __init__(
        self,
        kb_dir: str,
        embed_documents: Callable[[list[str]], list[list[float]]] | None = None,
        embed_query: Callable[[str], list[float]] | None = None,
        embedding_model: str = "",
        team_dir: str | None = None,
        glossary=None,
    ) -> None:
        self.kb_dir = kb_dir
        self.team_dir = team_dir  # base compartilhada da equipe (opcional)
        self.glossary = glossary  # rag.glossary.Glossary: sinônimos na busca por palavras
        self._embed_documents = embed_documents
        self._embed_query = embed_query
        self.embedding_model = embedding_model
        self.chunks: list[Chunk] = []
        self._bm25: BM25 | None = None
        self._vec_rows: list[int] = []   # índice do chunk -> linha na matriz normalizada
        self._matrix = None
        self._vector_blocked_until = 0.0
        self.last_report: IngestionReport | None = None
        self.loaded = False

    # ----------------------------- índice -------------------------------- #
    def reindex(self) -> IngestionReport:
        self.last_report = ingest(self.kb_dir, self._embed_documents, self.embedding_model,
                                  self.team_dir)
        self._load()
        return self.last_report

    def ensure_loaded(self) -> None:
        if not self.loaded:
            self.reindex()

    def _load(self) -> None:
        self.chunks = load_chunks()
        self._bm25 = BM25([tokenize(c.source + " " + c.text) for c in self.chunks])
        self._matrix, self._vec_rows = None, []
        if self._embed_query is not None:
            key_index, matrix = load_embeddings(self.embedding_model)
            if key_index:
                import numpy as np

                rows = [key_index.get(c.text_hash, -1) for c in self.chunks]
                if any(r >= 0 for r in rows):
                    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
                    self._matrix = matrix / np.where(norms == 0, 1, norms)
                    self._vec_rows = rows
        self.loaded = True

    @property
    def has_vectors(self) -> bool:
        return self._matrix is not None

    # ------------------------------ busca -------------------------------- #
    def search(self, query: str, k: int = 4) -> list[SearchResult]:
        self.ensure_loaded()
        if not self.chunks:
            return []
        pool = max(20, k * 5)

        tokens = tokenize(query)
        if self.glossary is not None:
            tokens = self.glossary.expand(tokens)
        lexical = self._bm25.scores(tokens) if self._bm25 else []
        lex_rank = [i for i in sorted(range(len(lexical)), key=lexical.__getitem__, reverse=True)
                    if lexical[i] > 0][:pool]

        vec_rank, vec_scores = self._vector_rank(query, pool)

        if vec_rank and lex_rank:
            fused: dict[int, float] = {}
            for rank_list in (lex_rank, vec_rank):
                for pos, idx in enumerate(rank_list):
                    fused[idx] = fused.get(idx, 0.0) + 1.0 / (RRF_K + pos + 1)
            best = sorted(fused, key=fused.__getitem__, reverse=True)[:k]
            return [SearchResult(self.chunks[i], fused[i], "híbrida") for i in best]
        if vec_rank:
            return [SearchResult(self.chunks[i], vec_scores[i], "semântica") for i in vec_rank[:k]]
        return [SearchResult(self.chunks[i], lexical[i], "palavras-chave") for i in lex_rank[:k]]

    def _vector_rank(self, query: str, pool: int) -> tuple[list[int], dict[int, float]]:
        if self._matrix is None or self._embed_query is None:
            return [], {}
        if time.monotonic() < self._vector_blocked_until:
            return [], {}
        try:
            import numpy as np

            q = np.asarray(self._embed_query(query), dtype=np.float32)
            q /= np.linalg.norm(q) or 1.0
            sims = self._matrix @ q
        except Exception as exc:  # noqa: BLE001 - sem crédito/rede: cai para BM25
            log.warning("Busca semântica indisponível (%s); usando só palavras-chave.",
                        describe_error(exc))
            self._vector_blocked_until = time.monotonic() + VECTOR_RETRY_AFTER_S
            return [], {}
        scored = {i: float(sims[row]) for i, row in enumerate(self._vec_rows) if row >= 0}
        ranked = sorted(scored, key=scored.__getitem__, reverse=True)[:pool]
        return ranked, scored


def format_results(results: list[SearchResult], max_chars: int = 1200) -> str:
    """Formata os trechos com a fonte — usado tanto pela tool do LLM quanto no modo offline."""
    if not results:
        return "Nenhum trecho relevante encontrado na base de conhecimento."
    parts = []
    for n, r in enumerate(results, 1):
        text = r.chunk.text if len(r.chunk.text) <= max_chars else r.chunk.text[:max_chars] + "…"
        parts.append(f"[{n}] Fonte: {r.citation()}\n{text}")
    return "\n\n---\n\n".join(parts)
