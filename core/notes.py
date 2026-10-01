"""Notas por cliente (`/nota` e `/cliente`).

    /nota Padaria Silva | trocou o certificado digital em 01/10
    /cliente Padaria Silva      -> notas + conversas anteriores que citam o cliente
    /cliente                    -> lista os clientes com notas

Cada cliente vira um arquivo `data/notas/<nome>.md`, legível e editável à mão.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from pathlib import Path

from core.export import slugify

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
                 author: str | None = None):
        self.local = Path(local)
        self.team = Path(team) if team else None
        self._author = author

    @property
    def author(self) -> str:
        if self._author is None:
            from core.team import user_name
            self._author = user_name()
        return self._author

    # ------------------------------ escrita ------------------------------ #
    def add(self, arg: str, now: datetime | None = None) -> str:
        now = now or datetime.now()
        name, sep, text = arg.partition("|")
        name, text = " ".join(name.split()), " ".join(text.split())
        if not sep or not name or not text:
            return USAGE
        if _path(name, self.local) is None:
            return f"⚠ Nome de cliente inválido: `{name}`. " + USAGE
        title = self.load(name)[0] if self.load(name)[1] else name
        warning = ""
        if self.team is not None:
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

    def load(self, name: str) -> tuple[str, list[tuple[str, str]]]:
        """(nome como foi cadastrado, [(quando, texto), ...]) em ordem de data."""
        title, merged = "", []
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
