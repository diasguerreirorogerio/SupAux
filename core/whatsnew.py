"""Novidades da versão: mostradas uma vez depois de atualizar o SupAux (`/novidades`).

O texto vem do `CHANGELOG.md` (seções `## 0.20.0`). A última versão vista fica em
`data/versao_vista.txt`; na primeira instalação nada é mostrado (tudo é novo).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

SEEN_FILE = Path("data/versao_vista.txt")
_SECTION = re.compile(r"^## (\d+(?:\.\d+)*)\s*$", re.M)


def changelog_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return base / "CHANGELOG.md"


def _version_key(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(p) for p in version.split("."))
    except ValueError:
        return (0,)


def parse_changelog(text: str) -> list[tuple[str, str]]:
    """[(versão, itens em Markdown), ...] na ordem do arquivo (mais nova primeiro)."""
    matches = list(_SECTION.finditer(text))
    out = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        out.append((match.group(1), text[match.end():end].strip()))
    return out


def notes_since(text: str, since: str, current: str, limit: int = 3) -> str:
    sections = [(v, body) for v, body in parse_changelog(text)
                if _version_key(since) < _version_key(v) <= _version_key(current)]
    parts = [f"**Versão {v}**\n\n{body}" for v, body in sections[:limit]]
    if len(sections) > limit:
        parts.append(f"*…e mais {len(sections) - limit} versão(ões): `/novidades tudo`.*")
    return "\n\n".join(parts)


def all_notes(text: str, limit: int | None = 3) -> str:
    sections = parse_changelog(text)
    shown = sections if limit is None else sections[:limit]
    parts = [f"**Versão {v}**\n\n{body}" for v, body in shown]
    if limit is not None and len(sections) > limit:
        parts.append("*Versões anteriores: `/novidades tudo`.*")
    return "\n\n".join(parts)


def _read_changelog() -> str:
    try:
        return changelog_path().read_text(encoding="utf-8")
    except OSError:
        return ""


def check_update(current: str, seen_file: Path = SEEN_FILE) -> str | None:
    """Aviso de novidades se a versão mudou desde a última execução (e grava a atual)."""
    from core import appdb

    try:
        seen = seen_file.read_text(encoding="utf-8").strip()
    except OSError:
        seen = ""
    db = appdb.backend(seen_file, SEEN_FILE)
    saved = False
    if db is not None:  # a versão vista é de cada analista, guardada no banco do SupAux
        try:
            seen = str(db.get_state("versao_vista", "") or "") or seen  # sem registro: vale o arquivo antigo
            if seen != current:
                db.set_state("versao_vista", current)
            saved = True
            seen_file.unlink(missing_ok=True)
        except (appdb.AppDbError, OSError):
            pass
    if seen == current:
        return None
    if not saved:
        try:
            seen_file.parent.mkdir(parents=True, exist_ok=True)
            seen_file.write_text(current, encoding="utf-8")
        except OSError:
            return None  # sem onde gravar: melhor não repetir o aviso a cada abertura
    if not seen:
        return None  # primeira instalação: tudo é novidade, não há o que destacar
    notes = notes_since(_read_changelog(), seen, current)
    if not notes:
        return None
    return f"🎉 **O SupAux foi atualizado para a versão {current}.** O que mudou:\n\n{notes}"


def command(arg: str) -> str:
    text = _read_changelog()
    if not text:
        return "Não encontrei o arquivo de novidades (CHANGELOG.md)."
    everything = arg.strip().lower() in ("tudo", "todas", "todos")
    return "## Novidades do SupAux\n\n" + all_notes(text, None if everything else 3)
