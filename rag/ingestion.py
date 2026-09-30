"""Ingestão da base de conhecimento (manuais, notas de versão, scripts SQL).

Fluxo incremental:
1. Varre `knowledge_base_dir` e calcula o hash de cada arquivo suportado.
2. Só relê e redivide em chunks os arquivos novos ou alterados.
3. Salva os chunks em `data/index/chunks.json` — suficiente para a busca
   lexical (BM25), que funciona 100% offline.
4. Opcionalmente (com chave e crédito na OpenAI) gera embeddings apenas dos
   chunks ainda sem vetor, com cache por hash do texto. Falha de rede ou falta
   de crédito NÃO interrompe a ingestão: a base segue funcionando via BM25.
"""
from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

INDEX_DIR = Path("data/index")
CHUNKS_FILE = INDEX_DIR / "chunks.json"
EMBEDDINGS_FILE = INDEX_DIR / "embeddings.npy"
EMBEDDINGS_KEYS_FILE = INDEX_DIR / "embeddings_keys.json"

TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".rst", ".sql", ".log", ".csv", ".json",
    ".xml", ".yaml", ".yml", ".ini", ".cfg", ".conf", ".html", ".htm",
}
SUPPORTED_EXTENSIONS = TEXT_EXTENSIONS | {".pdf", ".docx", ".eml", ".xlsx"}

CHUNK_SIZE = 1000
CHUNK_OVERLAP = 150
EMBED_BATCH = 64
TEAM_PREFIX = "equipe:"  # trechos da base compartilhada (":" não existe em nomes de arquivo)


@dataclass
class Chunk:
    id: str            # "<caminho relativo>::<n>"
    source: str        # caminho relativo à pasta da base
    file_hash: str
    text: str
    text_hash: str
    page: int | None = None


@dataclass
class IngestionReport:
    files_total: int = 0
    files_updated: int = 0
    files_removed: int = 0
    chunks_total: int = 0
    embedded_total: int = 0
    errors: list[str] = field(default_factory=list)
    embeddings_error: str | None = None
    team_files: int = 0
    team_unavailable: bool = False

    def summary(self) -> str:
        lines = [
            f"- Arquivos indexados: **{self.files_total}** "
            f"({self.files_updated} novos/alterados, {self.files_removed} removidos)",
            f"- Trechos (chunks): **{self.chunks_total}**",
            *([f"- Da base da equipe: **{self.team_files}** arquivo(s)"] if self.team_files else []),
            f"- Trechos com vetor semântico: **{self.embedded_total}**",
        ]
        if self.team_unavailable:
            lines.append("- ⚠ Base da equipe inacessível agora: usando a última cópia indexada")
        if self.embeddings_error:
            lines.append(f"- ⚠ Busca semântica indisponível: {self.embeddings_error} "
                         "(a busca por palavras-chave continua funcionando)")
        for err in self.errors[:10]:
            lines.append(f"- ⚠ {err}")
        return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Leitura de arquivos
# --------------------------------------------------------------------------- #
def _file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _load_pages(path: Path) -> list[tuple[str, int | None]]:
    """Retorna [(texto, página)] — página só faz sentido para PDF."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return [(page.extract_text() or "", i + 1) for i, page in enumerate(reader.pages)]
    if ext == ".docx":
        import docx

        document = docx.Document(str(path))
        parts = [p.text for p in document.paragraphs]
        for table in document.tables:
            for row in table.rows:
                parts.append(" | ".join(cell.text for cell in row.cells))
        return [("\n".join(parts), None)]
    if ext in (".html", ".htm"):
        return [(html_to_text(_read_text(path)), None)]
    if ext == ".eml":
        return [(_email_to_text(path.read_bytes()), None)]
    if ext == ".xlsx":
        return _xlsx_pages(path)
    return [(_read_text(path), None)]


# --------------------------------------------------------------------------- #
# HTML, e-mails e planilhas
# --------------------------------------------------------------------------- #
def html_to_text(markup: str) -> str:
    """Texto legível de um HTML: ignora scripts/estilos e quebra linha nos blocos."""
    from html.parser import HTMLParser

    class _Extractor(HTMLParser):
        BLOCKS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
                  "table", "section", "article", "pre", "blockquote"}

        def __init__(self) -> None:
            super().__init__(convert_charrefs=True)
            self.parts: list[str] = []
            self._skip = 0

        def handle_starttag(self, tag, attrs):
            if tag in ("script", "style", "head", "noscript"):
                self._skip += 1
            elif tag in self.BLOCKS:
                self.parts.append("\n")
            elif tag in ("td", "th"):
                self.parts.append(" | ")

        def handle_endtag(self, tag):
            if tag in ("script", "style", "head", "noscript") and self._skip:
                self._skip -= 1
            elif tag in self.BLOCKS:
                self.parts.append("\n")

        def handle_data(self, data):
            if not self._skip:
                self.parts.append(data)

    extractor = _Extractor()
    extractor.feed(markup)
    lines = (" ".join(line.split()) for line in "".join(extractor.parts).splitlines())
    return "\n".join(line for line in lines if line)


def _email_to_text(raw: bytes) -> str:
    """Cabeçalhos principais + corpo (texto puro ou, na falta, o HTML convertido)."""
    from email import policy
    from email.parser import BytesParser

    message = BytesParser(policy=policy.default).parsebytes(raw)
    header = "\n".join(f"{name}: {message[name]}" for name in ("From", "To", "Date", "Subject")
                       if message[name])
    body = message.get_body(preferencelist=("plain", "html"))
    text = ""
    if body is not None:
        text = body.get_content()
        if body.get_content_type() == "text/html":
            text = html_to_text(text)
    return f"{header}\n\n{text}".strip()


def _xlsx_pages(path: Path) -> list[tuple[str, int | None]]:
    """Uma "página" por aba; cada linha vira 'Coluna: valor | Coluna: valor'."""
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    pages: list[tuple[str, int | None]] = []
    try:
        for number, sheet in enumerate(workbook.worksheets, 1):
            rows = sheet.iter_rows(values_only=True)
            header = next(rows, None)
            if not header:
                continue
            names = [str(h).strip() if h is not None else f"Coluna {i + 1}"
                     for i, h in enumerate(header)]
            lines = [f"Planilha: {sheet.title}"]
            for row in rows:
                cells = [f"{names[i]}: {v}" for i, v in enumerate(row)
                         if v not in (None, "") and i < len(names)]
                if cells:
                    lines.append(" | ".join(cells))
            pages.append(("\n".join(lines), number))
    finally:
        workbook.close()
    return pages


def _splitter_for(ext: str):
    from langchain_text_splitters import Language, RecursiveCharacterTextSplitter

    if ext in (".md", ".markdown"):
        return RecursiveCharacterTextSplitter.from_language(
            Language.MARKDOWN, chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP
        )
    if ext == ".sql":
        # Prefere quebrar entre instruções / blocos de comentário
        return RecursiveCharacterTextSplitter(
            separators=[";\n\n", ";\n", "\n\n", "\n", " ", ""],
            keep_separator="end",
            chunk_size=CHUNK_SIZE,
            chunk_overlap=CHUNK_OVERLAP,
        )
    return RecursiveCharacterTextSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)


def _chunk_file(path: Path, rel: str, file_hash: str) -> list[Chunk]:
    splitter = _splitter_for(path.suffix.lower())
    chunks: list[Chunk] = []
    for text, page in _load_pages(path):
        for piece in splitter.split_text(text):
            piece = piece.strip()
            if len(piece) < 20:  # descarta ruído (cabeçalhos soltos, números de página)
                continue
            chunks.append(Chunk(
                id=f"{rel}::{len(chunks)}",
                source=rel,
                file_hash=file_hash,
                text=piece,
                text_hash=hashlib.sha256(piece.encode("utf-8")).hexdigest(),
                page=page,
            ))
    return chunks


# --------------------------------------------------------------------------- #
# Persistência
# --------------------------------------------------------------------------- #
def load_chunks() -> list[Chunk]:
    if not CHUNKS_FILE.exists():
        return []
    try:
        data = json.loads(CHUNKS_FILE.read_text(encoding="utf-8"))
        return [Chunk(**item) for item in data]
    except (ValueError, TypeError) as exc:
        log.warning("Índice de chunks corrompido (%s); será recriado.", exc)
        return []


def _save_chunks(chunks: list[Chunk]) -> None:
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CHUNKS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps([asdict(c) for c in chunks], ensure_ascii=False), encoding="utf-8")
    tmp.replace(CHUNKS_FILE)


def load_embeddings(model: str):
    """Retorna (dict text_hash -> índice, matriz numpy) ou (None, None)."""
    try:
        import numpy as np

        meta = json.loads(EMBEDDINGS_KEYS_FILE.read_text(encoding="utf-8"))
        if meta.get("model") != model:
            return None, None
        matrix = np.load(EMBEDDINGS_FILE)
        keys = meta["keys"]
        if len(keys) != matrix.shape[0]:
            return None, None
        return {k: i for i, k in enumerate(keys)}, matrix
    except (OSError, ValueError, KeyError, ImportError):
        return None, None


def _save_embeddings(model: str, keys: list[str], matrix) -> None:
    import numpy as np

    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    np.save(EMBEDDINGS_FILE, matrix)
    EMBEDDINGS_KEYS_FILE.write_text(json.dumps({"model": model, "keys": keys}), encoding="utf-8")


# --------------------------------------------------------------------------- #
# Ingestão
# --------------------------------------------------------------------------- #
def _list_files(folder: Path) -> list[Path]:
    return sorted(
        p for p in folder.rglob("*")
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS and not p.name.startswith(".")
    )


def resolve_source(source: str, kb_dir: str | Path, team_dir: str | Path | None = None) -> Path:
    """Caminho do arquivo original de um trecho (local ou da base da equipe)."""
    if source.startswith(TEAM_PREFIX) and team_dir:
        return Path(team_dir) / source[len(TEAM_PREFIX):]
    return Path(kb_dir) / source


def ingest(
    kb_dir: str | Path,
    embed_fn: Callable[[list[str]], list[list[float]]] | None = None,
    embedding_model: str = "",
    team_dir: str | Path | None = None,
) -> IngestionReport:
    """Atualiza o índice de forma incremental. Nunca levanta exceção por falha de embeddings.

    `team_dir`: base compartilhada da equipe (pasta de rede); seus trechos ganham o
    prefixo `equipe:`. Se a pasta estiver inacessível, os trechos já indexados dela
    são mantidos (a busca continua funcionando com a rede fora do ar)."""
    report = IngestionReport()
    kb_path = Path(kb_dir)
    kb_path.mkdir(parents=True, exist_ok=True)

    previous = load_chunks()
    by_source: dict[str, list[Chunk]] = {}
    for chunk in previous:
        by_source.setdefault(chunk.source, []).append(chunk)

    entries = [(p, p.relative_to(kb_path).as_posix()) for p in _list_files(kb_path)]
    chunks: list[Chunk] = []
    seen: set[str] = set()
    if team_dir:
        team_path = Path(team_dir)
        try:
            if not team_path.is_dir():
                raise OSError(f"pasta não encontrada: {team_path}")
            entries += [(p, TEAM_PREFIX + p.relative_to(team_path).as_posix())
                        for p in _list_files(team_path)]
        except OSError as exc:
            log.warning("Base da equipe inacessível (%s): %s", team_path, exc)
            report.team_unavailable = True
            for source, old in by_source.items():  # mantém o que já estava indexado
                if source.startswith(TEAM_PREFIX):
                    chunks.extend(old)
                    seen.add(source)
    files = [p for p, _ in entries]
    for path, rel in entries:
        seen.add(rel)
        try:
            fhash = _file_hash(path)
            old = by_source.get(rel)
            if old and old[0].file_hash == fhash:
                chunks.extend(old)
                continue
            chunks.extend(_chunk_file(path, rel, fhash))
            report.files_updated += 1
        except (KeyboardInterrupt, SystemExit):
            raise
        except BaseException as exc:  # noqa: BLE001 - um arquivo ruim não derruba a ingestão
            # BaseException: extensões em Rust (ex.: cryptography via pypdf) sinalizam
            # falhas internas com PanicException, que não herda de Exception.
            log.warning("Falha ao ler %s: %s", rel, exc)
            report.errors.append(f"{rel}: {exc}")
    report.files_removed = len(set(by_source) - seen)
    report.files_total = len(files) - len(report.errors)
    report.team_files = sum(1 for _, rel in entries if rel.startswith(TEAM_PREFIX))
    report.chunks_total = len(chunks)
    _save_chunks(chunks)

    if embed_fn is not None:
        try:
            report.embedded_total = _update_embeddings(chunks, embed_fn, embedding_model)
        except Exception as exc:  # noqa: BLE001 - sem crédito/rede: segue só com BM25
            log.warning("Embeddings indisponíveis: %s", exc)
            report.embeddings_error = describe_error(exc)
            key_index, _ = load_embeddings(embedding_model)
            if key_index:
                report.embedded_total = sum(1 for c in chunks if c.text_hash in key_index)
    log.info("Ingestão concluída: %s arquivos, %s chunks", report.files_total, report.chunks_total)
    return report


def _update_embeddings(chunks: list[Chunk], embed_fn, model: str) -> int:
    import numpy as np

    key_index, matrix = load_embeddings(model)
    key_index = key_index or {}
    wanted = list(dict.fromkeys(c.text_hash for c in chunks))
    texts = {c.text_hash: c.text for c in chunks}
    missing = [h for h in wanted if h not in key_index]

    vectors: dict[str, np.ndarray] = {h: matrix[i] for h, i in key_index.items() if h in texts}
    try:
        for start in range(0, len(missing), EMBED_BATCH):
            batch = missing[start:start + EMBED_BATCH]
            for h, vec in zip(batch, embed_fn([texts[h] for h in batch])):
                vectors[h] = np.asarray(vec, dtype=np.float32)
    finally:
        # Salva o que já foi calculado, mesmo se o crédito acabar no meio
        if vectors:
            keys = [h for h in wanted if h in vectors]
            _save_embeddings(model, keys, np.vstack([vectors[h] for h in keys]))
    return sum(1 for c in chunks if c.text_hash in vectors)


def import_files(paths: list[str], kb_dir: str | Path) -> tuple[list[str], list[str]]:
    """Copia arquivos (ou pastas) para `<base>/importados`, sem sobrescrever nada.

    Retorna (importados, ignorados). Formatos não suportados são ignorados e um
    arquivo com o mesmo conteúdo de um já importado não é duplicado.
    """
    import shutil

    target = Path(kb_dir) / "importados"
    copied: list[str] = []
    skipped: list[str] = []
    files: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            files.extend(f for f in sorted(p.rglob("*")) if f.is_file())
        elif p.is_file():
            files.append(p)
        else:
            skipped.append(p.name)
    for src in files:
        if src.suffix.lower() not in SUPPORTED_EXTENSIONS or src.name.startswith("."):
            skipped.append(src.name)
            continue
        target.mkdir(parents=True, exist_ok=True)
        dest, n = target / src.name, 1
        while dest.exists() and _file_hash(dest) != _file_hash(src):
            dest, n = target / f"{src.stem} ({n}){src.suffix}", n + 1
        if not dest.exists():
            shutil.copy2(src, dest)
        copied.append(dest.name)
    return copied, skipped


def describe_error(exc: Exception) -> str:
    """Mensagem curta e amigável para erros da OpenAI (sem chave, sem crédito, rede)."""
    try:
        import openai
    except ImportError:  # pragma: no cover
        return str(exc)
    if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
        return "chave da OpenAI inválida ou sem permissão"
    if isinstance(exc, openai.RateLimitError):
        if getattr(exc, "code", None) == "insufficient_quota":
            return "conta OpenAI sem créditos"
        return "limite de requisições da OpenAI atingido"
    if isinstance(exc, (openai.APIConnectionError, openai.APITimeoutError)):
        return "sem conexão com a OpenAI"
    if isinstance(exc, openai.NotFoundError):
        return "modelo não encontrado na OpenAI"
    return str(exc) or exc.__class__.__name__
