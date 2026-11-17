"""Histórico das conversas no banco do SupAux, com a mesma cara dos arquivos de `data/conversas`.

As conversas continuam no formato de sempre (um texto Markdown com `### Quem — data hora` por
mensagem), mas ficam na tabela `conversas`, uma linha por conversa e por analista. Para o histórico,
os relatórios e o `/continuar` não precisarem saber a diferença, `DbDirectory` e `DbConversation`
imitam a parte de `Path` que eles usam (`glob`, `stem`, `name`, `read_text`, `unlink`, `resolve`).

`resolve(pasta)` devolve a pasta de arquivos como está, ou o `DbDirectory` quando há banco em uso e a
pasta é a padrão. Conversas gravadas em arquivo enquanto o banco estava fora do ar aparecem juntas e
entram no banco na abertura seguinte.

Abrir uma conversa pelo link do histórico grava uma cópia só para leitura em `data/cache/conversas`
(descartável: o original é o do banco).
"""
from __future__ import annotations

import logging
from datetime import datetime
from functools import total_ordering
from pathlib import Path

from core import appdb, storage

log = logging.getLogger(__name__)

HISTORY_DIR = Path("data/conversas")
CACHE_DIR = Path("data/cache/conversas")
_STEM_TIME = "%Y-%m-%d_%H%M%S"


@total_ordering
class DbConversation:
    """Uma conversa do banco, usada como se fosse o arquivo `AAAA-MM-DD_HHMMSS.md`."""

    def __init__(self, directory: "DbDirectory", stem: str, text: str) -> None:
        self.directory, self.stem, self._text = directory, stem, text

    @property
    def name(self) -> str:
        return f"{self.stem}.md"

    def read_text(self, encoding: str | None = None) -> str:
        return self._text

    def resolve(self) -> Path:
        """Cópia para abrir no programa de texto do computador (usada nos links do histórico)."""
        target = (CACHE_DIR / self.name)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(self._text, encoding="utf-8")
        except OSError as exc:
            log.warning("Não foi possível criar a cópia da conversa: %s", exc)
        return target.resolve()

    def unlink(self) -> None:
        self.directory.delete(self.stem)

    def exists(self) -> bool:
        return True

    def append(self, who: str, stamp: str, text: str) -> None:
        self.directory.append(self.stem, f"### {who} — {stamp}\n\n{text}\n\n")

    def __lt__(self, other) -> bool:
        return self.name < other.name

    def __eq__(self, other) -> bool:
        return getattr(other, "name", None) == self.name

    def __hash__(self) -> int:
        return hash(self.name)

    def __str__(self) -> str:
        return f"banco do SupAux: {self.name}"


class DbDirectory:
    def __init__(self, db, fallback: Path = HISTORY_DIR) -> None:
        self.db = db
        self.fallback = Path(fallback)

    def exists(self) -> bool:
        return True

    def __str__(self) -> str:
        return "o banco do SupAux"

    @staticmethod
    def _like(pattern: str) -> str:
        stem = pattern[:-3] if pattern.endswith(".md") else pattern
        escaped = stem.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return escaped.replace("*", "%")

    def glob(self, pattern: str = "*.md") -> list:
        found: list = []
        try:
            rows = self.db.query("SELECT stem, texto FROM conversas WHERE analista = %s AND stem LIKE %s "
                                 "ORDER BY stem", (self.db.analyst, self._like(pattern)))
            found = [DbConversation(self, r["stem"], r["texto"]) for r in rows]
        except appdb.AppDbError as exc:
            log.warning("Conversas do banco indisponíveis: %s", exc)
        if self.fallback.exists():  # gravadas em arquivo enquanto o banco estava fora do ar
            found += list(self.fallback.glob(pattern))
        return found

    def newest(self, limit: int, pattern: str = "*.md") -> list:
        """As `limit` conversas mais recentes (sem carregar o texto de todas as outras)."""
        found: list = []
        try:
            rows = self.db.query("SELECT stem, texto FROM conversas WHERE analista = %s AND stem LIKE %s "
                                 "ORDER BY stem DESC LIMIT %s", (self.db.analyst, self._like(pattern), limit))
            found = [DbConversation(self, r["stem"], r["texto"]) for r in rows]
        except appdb.AppDbError as exc:
            log.warning("Conversas do banco indisponíveis: %s", exc)
        if self.fallback.exists():
            found += list(self.fallback.glob(pattern))
        return sorted(found, key=lambda c: c.name, reverse=True)[:limit]

    def start(self, now: datetime | None = None) -> DbConversation:
        now = now or datetime.now()
        base, n = f"{now:{_STEM_TIME}}", 1
        header = f"# Atendimento SupAux — {now:%d/%m/%Y %H:%M}\n\n"
        while True:  # duas conversas no mesmo segundo não se misturam
            stem = base if n == 1 else f"{base}_{n}"
            if self.db.execute("INSERT INTO conversas (analista, stem, iniciada, texto) VALUES (%s, %s, %s, %s) "
                               "ON CONFLICT DO NOTHING", (self.db.analyst, stem, now.replace(microsecond=0), header)):
                return DbConversation(self, stem, header)
            n += 1

    def append(self, stem: str, text: str) -> None:
        self.db.execute("UPDATE conversas SET texto = texto || %s, atualizada = now() "
                        "WHERE analista = %s AND stem = %s", (text, self.db.analyst, stem))

    def delete(self, stem: str) -> None:
        self.db.execute("DELETE FROM conversas WHERE analista = %s AND stem = %s", (self.db.analyst, stem))


def newest(directory, limit: int, pattern: str = "*.md") -> list:
    """As conversas mais recentes primeiro, do banco (consulta limitada) ou da pasta."""
    where = resolve(directory)
    if isinstance(where, DbDirectory):
        return where.newest(limit, pattern)
    if not Path(where).exists():
        return []
    return sorted(Path(where).glob(pattern), key=lambda p: p.name, reverse=True)[:limit]


def resolve(directory):
    """A pasta de arquivos, ou o banco do SupAux quando ele está em uso e a pasta é a padrão."""
    db = appdb.backend(directory, HISTORY_DIR)
    return DbDirectory(db, Path(directory)) if db is not None else directory


def append_message(current, who: str, stamp: str, text: str, directory: Path = HISTORY_DIR):
    """Grava uma mensagem; devolve a conversa em uso (nova ou a mesma, em banco ou em arquivo)."""
    where = resolve(directory)
    if isinstance(where, DbDirectory):
        try:
            if current is None:
                current = where.start()
            if isinstance(current, DbConversation):
                current.append(who, stamp, text)
                return current
        except appdb.AppDbError as exc:
            log.warning("Conversa gravada em arquivo (banco indisponível): %s", exc)
    if current is None or isinstance(current, DbConversation):  # plano B: arquivo
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        if current is None:
            stem = f"{datetime.now():{_STEM_TIME}}"
            path, n = directory / f"{stem}.md", 2
            while path.exists():
                path, n = directory / f"{stem}_{n}.md", n + 1
            path.write_text(f"# Atendimento SupAux — {datetime.now():%d/%m/%Y %H:%M}\n\n", encoding="utf-8")
        else:  # a conversa já está no banco: o que faltar entra nela na próxima abertura
            path = directory / current.name
        current = path
    with Path(current).open("a", encoding="utf-8") as fh:
        fh.write(f"### {who} — {stamp}\n\n{text}\n\n")
    return current


@storage.importer("conversas")
def import_files(db, data_dir: Path) -> int:
    folder = data_dir / HISTORY_DIR.name
    if not folder.is_dir():
        return 0
    count = 0
    for path in sorted(folder.glob("*.md")):
        if not storage.begin(db, path):
            continue
        try:
            started = datetime.strptime(path.stem[:17], _STEM_TIME)
        except ValueError:
            started = datetime.fromtimestamp(path.stat().st_mtime)
        text = path.read_text(encoding="utf-8")
        db.execute("INSERT INTO conversas (analista, stem, iniciada, texto) VALUES (%s, %s, %s, %s) "
                   "ON CONFLICT (analista, stem) DO UPDATE SET texto = conversas.texto || excluded.texto, "
                   "atualizada = now()", (db.analyst, path.stem, started, text))
        storage.finish(db, path)
        count += 1
    return count
