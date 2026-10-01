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


def add_note(arg: str, directory: Path = NOTES_DIR, now: datetime | None = None) -> str:
    now = now or datetime.now()
    name, sep, text = arg.partition("|")
    name, text = " ".join(name.split()), " ".join(text.split())
    if not sep or not name or not text:
        return USAGE
    path = _path(name, directory)
    if path is None:
        return f"⚠ Nome de cliente inválido: `{name}`. " + USAGE
    directory.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", encoding="utf-8") as fh:
        if new:
            fh.write(f"# {name}\n\n")
        fh.write(f"- **{now:%d/%m/%Y %H:%M}** — {text}\n")
    return f"📝 Nota registrada para **{_title(path) or name}**. Veja com `/cliente {name}`."


def _title(path: Path) -> str:
    try:
        first = path.read_text(encoding="utf-8").split("\n", 1)[0]
    except OSError:
        return ""
    return first[2:].strip() if first.startswith("# ") else path.stem


def load_notes(name: str, directory: Path = NOTES_DIR) -> tuple[str, list[tuple[str, str]]]:
    """(nome como foi cadastrado, [(quando, texto), ...]) — vazio se não houver notas."""
    path = _path(name, directory)
    if path is None or not path.exists():
        return name, []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = _ENTRY.match(line.strip())
        if match:
            entries.append((match.group(1), match.group(2)))
        elif line.strip() and not line.startswith("# ") and entries:
            when, text = entries[-1]  # continuação editada à mão
            entries[-1] = (when, text + " " + line.strip())
    return _title(path), entries


def notes_text(name: str, directory: Path = NOTES_DIR) -> str:
    """Notas em Markdown (também usado pela ferramenta da IA)."""
    title, entries = load_notes(name, directory)
    if not entries:
        return ""
    lines = [f"**Notas de {title}** ({len(entries)}):", ""]
    lines += [f"- **{when}** — {text}" for when, text in reversed(entries)]  # mais recentes primeiro
    return "\n".join(lines)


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
    if not directory.exists():
        return []
    return [load_notes(p.stem, directory)[0] for p in sorted(directory.glob("*.md"))]


def clients_catalog(directory: Path = NOTES_DIR) -> str:
    files = sorted(directory.glob("*.md")) if directory.exists() else []
    if not files:
        return "Nenhum cliente com notas ainda. " + USAGE
    lines = ["| Cliente | Notas | Última |", "|---|---|---|"]
    rows = []
    for path in files:
        title, entries = load_notes(path.stem, directory)
        if entries:
            rows.append((title, len(entries), entries[-1][0]))
    for title, count, last in sorted(rows, key=lambda r: r[0].lower()):
        lines.append(f"| {title.replace('|', '/')} | {count} | {last} |")
    return "\n".join(lines) + "\n\nVeja um cliente com `/cliente <nome>`."
