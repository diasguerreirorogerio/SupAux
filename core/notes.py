"""Notas por cliente (`/nota` e `/cliente`).

    /nota Padaria Silva | trocou o certificado digital em 01/10
    /cliente Padaria Silva      -> notas + conversas anteriores que citam o cliente
    /cliente                    -> lista os clientes com notas
    /nota desfazer              -> apaga a sua última nota (cliente errado, erro de digitação)

Cada cliente vira um arquivo `data/notas/<nome>.md`, legível e editável à mão.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from datetime import datetime
from pathlib import Path

from core import appdb, storage
from core.export import slugify

log = logging.getLogger(__name__)

NOTES_DIR = Path("data/notas")
_ENTRY = re.compile(r"^- \*\*(.+?)\*\* — (.*)$")

USAGE = ("Uso: `/nota <cliente> | <texto>`. Ex.: `/nota Padaria Silva | trocou o "
         "certificado digital`. Veja com `/cliente Padaria Silva`.")


def _path(name: str, directory: Path) -> Path | None:
    """Arquivo do cliente; None se o nome não tiver letras nem números."""
    if not re.search(r"[A-Za-z0-9]", unicodedata.normalize("NFKD", name)):
        return None
    return directory / f"{slugify(name)}.md"


class NoteBook:
    """Notas locais (`data/notas`) + da equipe (`<pasta da equipe>/notas`, quando configurada).

    Na pasta da equipe cada cliente é uma pasta e cada analista escreve só no próprio
    arquivo (`notas/<cliente>/<analista>.md`): sem conflito em pasta de rede. A leitura
    junta tudo em ordem de data, com o nome de quem anotou."""

    def __init__(self, local: Path = NOTES_DIR, team: Path | None = None,
                 author: str | None = None, db=None):
        self.local = Path(local)
        self.team = Path(team) if team else None
        self._author = author
        self._db_fixed = db

    @property
    def db(self):
        """Banco do SupAux: as notas ficam lá, compartilhadas por todos os analistas."""
        if self._db_fixed is not None:
            return self._db_fixed
        return appdb.backend(self.local, NOTES_DIR)

    @property
    def author(self) -> str:
        if self._author is None:
            from core.team import user_name
            self._author = user_name()
        return self._author

    # ------------------------------ escrita ------------------------------ #
    def add(self, arg: str, now: datetime | None = None) -> str:
        now = now or datetime.now()
        if arg.strip().lower() in ("desfazer", "apagar última", "apagar ultima"):
            return self.undo_last()
        name, sep, text = arg.partition("|")
        name, text = " ".join(name.split()), " ".join(text.split())
        if not sep or not name or not text:
            return USAGE
        if _path(name, self.local) is None:
            return f"⚠ Nome de cliente inválido: `{name}`. " + USAGE
        loaded = self.load(name)
        title = loaded[0] if loaded[1] else name
        warning = ""
        db = self.db
        if db is not None:
            try:
                db.execute("INSERT INTO notas (chave, cliente, analista, quando, texto) VALUES (%s, %s, %s, %s, %s)",
                           (slugify(name), title, db.analyst, now.replace(microsecond=0), text))
                return (f"📝 Nota registrada para **{title}** e compartilhada com a equipe. "
                        f"Veja com `/cliente {name}`.")
            except appdb.AppDbError as exc:
                log.warning("Nota gravada em arquivo (banco indisponível): %s", exc)
                warning = " ⚠ Banco do SupAux indisponível: a nota ficou só neste computador."
        if self.team is not None and db is None:
            path = self.team / slugify(name) / f"{self.author}.md"
            try:
                _append(path, title, now, text)
                return (f"📝 Nota registrada para **{title}** e compartilhada com a equipe. "
                        f"Veja com `/cliente {name}`.")
            except OSError:
                warning = (" ⚠ Pasta da equipe indisponível: a nota ficou só neste "
                           "computador.")
        _append(_path(name, self.local), title, now, text)
        return f"📝 Nota registrada para **{title}**.{warning} Veja com `/cliente {name}`."

    def undo_last(self) -> str:
        """`/nota desfazer`: apaga a SUA última nota (anotou no cliente errado, com erro de digitação...)."""
        db = self.db
        if db is not None:
            try:
                row = db.one("DELETE FROM notas WHERE id = (SELECT id FROM notas WHERE analista = %s "
                             "ORDER BY id DESC LIMIT 1) RETURNING cliente, quando, texto", (db.analyst,))
                if row is None:
                    return "Você ainda não escreveu nenhuma nota."
                return (f"↩ Nota apagada de **{row['cliente']}** ({row['quando']:%d/%m/%Y %H:%M}): {row['texto']}")
            except appdb.AppDbError as exc:
                return f"⚠ Não foi possível apagar a nota: {exc}."
        files = [p for p in self.local.glob("*.md")] if self.local.exists() else []
        if self.team is not None:
            try:
                files += list(self.team.glob(f"*/{self.author}.md"))
            except OSError:
                pass
        candidates = [p for p in files if _read_entries(p)[1]]
        if not candidates:
            return "Você ainda não escreveu nenhuma nota."
        path = max(candidates, key=lambda p: p.stat().st_mtime)
        title, entries = _read_entries(path)
        when, text = entries[-1]
        lines = path.read_text(encoding="utf-8").splitlines()
        last = max(i for i, line in enumerate(lines) if _ENTRY.match(line.strip()))
        kept = lines[:last]
        if any(_ENTRY.match(line.strip()) for line in kept):
            path.write_text("\n".join(kept).rstrip() + "\n", encoding="utf-8")
        else:
            path.unlink()  # era a única nota do cliente
        return f"↩ Nota apagada de **{title or path.stem}** ({when}): {text}"

    # ------------------------------ leitura ------------------------------ #
    def _files(self, name: str) -> list[tuple[Path, str]]:
        """(arquivo, autor) com notas do cliente; autor '' = nota local."""
        files = []
        local = _path(name, self.local)
        if local is not None and local.exists():
            files.append((local, ""))
        if self.team is not None:
            folder = self.team / slugify(name)
            try:
                files += [(f, f.stem) for f in sorted(folder.glob("*.md"))]
            except OSError:
                pass
        return files

    def _db_rows(self, name: str) -> list[dict] | None:
        db = self.db
        if db is None:
            return None
        try:
            return db.query("SELECT cliente, analista, quando, texto FROM notas WHERE chave = %s "
                            "ORDER BY quando, id", (slugify(name),))
        except appdb.AppDbError as exc:
            log.warning("Notas do banco indisponíveis: %s", exc)
            return None

    def load(self, name: str) -> tuple[str, list[tuple[str, str]]]:
        """(nome como foi cadastrado, [(quando, texto), ...]) em ordem de data."""
        title, merged = "", []
        rows = self._db_rows(name)
        if rows:
            me = self.db.analyst
            title = rows[0]["cliente"]
            merged = [(f"{r['quando']:%d/%m/%Y %H:%M}",
                       r["texto"] + (f" *({r['analista']})*" if r["analista"] != me else "")) for r in rows]
        for path, author in self._files(name):
            file_title, entries = _read_entries(path)
            title = title or file_title
            suffix = f" *({author})*" if author and self.team is not None else ""
            merged += [(when, text + suffix) for when, text in entries]
        merged.sort(key=lambda e: _when_key(e[0]))
        return (title or name), merged

    def text(self, name: str) -> str:
        """Notas em Markdown (também usado pela ferramenta da IA)."""
        title, entries = self.load(name)
        if not entries:
            return ""
        lines = [f"**Notas de {title}** ({len(entries)}):", ""]
        lines += [f"- **{when}** — {text}" for when, text in reversed(entries)]  # recentes primeiro
        return "\n".join(lines)

    def keys(self) -> list[str]:
        """Identificadores (slug) dos clientes com notas, locais ou da equipe."""
        keys = set()
        db = self.db
        if db is not None:
            try:
                keys |= {r["chave"] for r in db.query("SELECT DISTINCT chave FROM notas")}
            except appdb.AppDbError as exc:
                log.warning("Notas do banco indisponíveis: %s", exc)
        if self.local.exists():
            keys |= {p.stem for p in self.local.glob("*.md")}
        if self.team is not None:
            try:
                keys |= {p.name for p in self.team.iterdir() if p.is_dir()}
            except OSError:
                pass
        return sorted(keys)

    def names(self) -> list[str]:
        return [self.load(key)[0] for key in self.keys()]

    def raw_text(self, key: str) -> str:
        """Todo o texto das notas do cliente (para a busca do /procurar)."""
        parts = []
        rows = self._db_rows(key)
        if rows:
            parts.append("\n".join(r["texto"] for r in rows))
        for path, _ in self._files(key):
            try:
                parts.append(path.read_text(encoding="utf-8"))
            except OSError:
                continue
        return "\n".join(parts)

    def catalog(self) -> str:
        rows = []
        for key in self.keys():
            title, entries = self.load(key)
            if entries:
                rows.append((title, len(entries), entries[-1][0]))
        if not rows:
            return "Nenhum cliente com notas ainda. " + USAGE
        lines = ["| Cliente | Notas | Última |", "|---|---|---|"]
        for title, count, last in sorted(rows, key=lambda r: r[0].lower()):
            lines.append(f"| {title.replace('|', '/')} | {count} | {last} |")
        shared = " Notas compartilhadas com a equipe." if self.team is not None else ""
        return "\n".join(lines) + f"\n\nVeja um cliente com `/cliente <nome>`.{shared}"


def _append(path: Path, title: str, now: datetime, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", encoding="utf-8") as fh:
        if new:
            fh.write(f"# {title}\n\n")
        fh.write(f"- **{now:%d/%m/%Y %H:%M}** — {text}\n")


def _when_key(when: str) -> datetime:
    try:
        return datetime.strptime(when, "%d/%m/%Y %H:%M")
    except ValueError:
        return datetime.max  # data editada à mão: vai para o fim


def _read_entries(path: Path) -> tuple[str, list[tuple[str, str]]]:
    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return "", []
    entries = []
    for line in content.splitlines():
        match = _ENTRY.match(line.strip())
        if match:
            entries.append((match.group(1), match.group(2)))
        elif line.strip() and not line.startswith("# ") and entries:
            when, text = entries[-1]  # continuação editada à mão
            entries[-1] = (when, text + " " + line.strip())
    return _title(path), entries


def _title(path: Path) -> str:
    try:
        first = path.read_text(encoding="utf-8").split("\n", 1)[0]
    except OSError:
        return ""
    return first[2:].strip() if first.startswith("# ") else path.stem


# Atalhos com a pasta local (compatibilidade)
def add_note(arg: str, directory: Path = NOTES_DIR, now: datetime | None = None) -> str:
    return NoteBook(directory).add(arg, now)


def load_notes(name: str, directory: Path = NOTES_DIR) -> tuple[str, list[tuple[str, str]]]:
    return NoteBook(directory).load(name)


def notes_text(name: str, directory: Path = NOTES_DIR) -> str:
    return NoteBook(directory).text(name)


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def find_clients(text: str, names: list[str], limit: int = 2) -> list[str]:
    """Clientes (dentre `names`) citados no texto: palavra inteira, sem acentos, 3+ letras;
    nomes mais longos primeiro ("Padaria Silva Filial" antes de "Padaria Silva")."""
    folded = f" {_fold(text)} "
    found = []
    for name in names:
        key = _fold(name).strip()
        if len(key) >= 3 and re.search(rf"(?<!\w){re.escape(key)}(?!\w)", folded):
            found.append(name)
    return sorted(found, key=len, reverse=True)[:limit]


def client_names(directory: Path = NOTES_DIR) -> list[str]:
    return NoteBook(directory).names()


def clients_catalog(directory: Path = NOTES_DIR) -> str:
    return NoteBook(directory).catalog()


@storage.importer("notas de clientes")
def import_files(db, data_dir: Path) -> int:
    """data/notas/*.md (e as suas notas na pasta da equipe) -> tabela notas, compartilhada."""
    return import_notes(db, data_dir / NOTES_DIR.name)


def import_notes(db, folder: Path, team: Path | None = None, author: str | None = None) -> int:
    count = 0
    sources = []
    if folder.is_dir():
        sources += [(p, db.analyst) for p in sorted(folder.glob("*.md"))]
    if team is not None and team.is_dir():
        mine = author or db.analyst
        sources += [(p, mine) for p in sorted(team.glob(f"*/{mine}.md"))]
    for path, owner in sources:
        if not storage.begin(db, path):
            continue
        title, entries = _read_entries(path)
        with db.transaction() as tx:
            for when, text in entries:
                tx.execute("INSERT INTO notas (chave, cliente, analista, quando, texto) VALUES (%s, %s, %s, %s, %s)",
                           (slugify(title or path.stem), title or path.stem, owner,
                            min(_when_key(when), datetime.now()), text))
        storage.finish(db, path)
        count += len(entries)
    return count
