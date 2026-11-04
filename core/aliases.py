"""Atalhos de comando definidos pela equipe (`/atalhos`, `/atalho`).

Arquivo `data/atalhos.txt` (e, se houver, `<pasta da equipe>/atalhos.txt`), uma
linha por atalho:

    sl = /rodar sessoes_lentas minutos=5
    ok = /modelo chamado_resolvido

Digitar `/sl` executa o comando completo; o que vier depois do atalho é
acrescentado no fim (`/ok cliente=Maria`). Atalhos locais vencem os da equipe
e nunca substituem um comando do SupAux.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

from core import appdb, storage

log = logging.getLogger(__name__)

ALIASES_FILE = Path("data/atalhos.txt")
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,19}$")
USAGE = ("Uso: `/atalho <nome> = /comando ...` (ex.: `/atalho sl = /rodar sessoes_lentas "
         "minutos=5`) · `/atalho remover <nome>` · `/atalhos` lista.")


def parse_line(line: str) -> tuple[str, str] | None:
    line = line.strip()
    if not line or line.startswith("#") or "=" not in line:
        return None
    name, _, target = line.partition("=")
    name, target = name.strip().lstrip("/").lower(), " ".join(target.split())
    if not _NAME.match(name) or not target.startswith("/") or len(target) < 2:
        return None
    return name, target


def _read(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return out
    for line in lines:
        parsed = parse_line(line)
        if parsed:
            out[parsed[0]] = parsed[1]
    return out


def load(local: Path = ALIASES_FILE, team: Path | None = None) -> dict[str, tuple[str, str]]:
    """{'/sl': ('/rodar sessoes_lentas minutos=5', 'local'|'equipe')}."""
    found: dict[str, tuple[str, str]] = {}
    if team is not None:
        found.update({f"/{n}": (t, "equipe") for n, t in _read(team).items()})
    own = _db_read(local)
    found.update({f"/{n}": (t, "local") for n, t in (own if own is not None else _read(local)).items()})
    return found


def _db_read(path: Path, db=None) -> dict[str, str] | None:
    """Atalhos do analista no banco; None se não há banco (ou ele caiu): vale o arquivo."""
    db = db or appdb.backend(path, ALIASES_FILE)
    if db is None:
        return None
    try:
        return {r["nome"]: r["comando"] for r in db.query(
            "SELECT nome, comando FROM atalhos WHERE analista = %s ORDER BY nome", (db.analyst,))}
    except appdb.AppDbError as exc:
        log.warning("Atalhos do banco indisponíveis: %s", exc)
        return None


def expand(target: str, extra: str) -> str:
    return f"{target} {extra}".strip() if extra else target


def add(arg: str, builtins: set[str], path: Path = ALIASES_FILE) -> str:
    words = arg.split()
    if words and words[0].lower() in ("remover", "apagar", "excluir"):
        if len(words) < 2:
            return USAGE
        name = words[1].lstrip("/").lower()
        db = appdb.backend(path, ALIASES_FILE)
        if db is not None:
            try:
                if db.execute("DELETE FROM atalhos WHERE analista = %s AND nome = %s", (db.analyst, name)):
                    return f"🗑 Atalho `/{name}` removido."
            except appdb.AppDbError as exc:
                log.warning("Atalho não removido do banco: %s", exc)
        current = _read(path)
        if name not in current:
            return f"Não há atalho local `/{name}` (atalhos da equipe ficam no arquivo da equipe)."
        kept = [line for line in _raw_lines(path) if (parse_line(line) or ("",))[0] != name]
        path.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
        return f"🗑 Atalho `/{name}` removido."
    parsed = parse_line(arg)
    if parsed is None:
        return USAGE
    name, target = parsed
    if f"/{name}" in builtins:
        return f"⚠ `/{name}` já é um comando do SupAux. Escolha outro nome."
    if target.split()[0].lower().lstrip("/") == name:
        return "⚠ O atalho não pode chamar a si mesmo."
    db = appdb.backend(path, ALIASES_FILE)
    if db is not None:
        try:
            db.execute("INSERT INTO atalhos (analista, nome, comando) VALUES (%s, %s, %s) "
                       "ON CONFLICT (analista, nome) DO UPDATE SET comando = excluded.comando",
                       (db.analyst, name, target))
            return f"⚡ Atalho criado: `/{name}` → `{target}`"
        except appdb.AppDbError as exc:
            log.warning("Atalho gravado em arquivo (banco indisponível): %s", exc)
    lines = [line for line in _raw_lines(path) if (parse_line(line) or ("",))[0] != name]
    lines.append(f"{name} = {target}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return f"⚡ Atalho criado: `/{name}` → `{target}`"


def _raw_lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return []


def catalog(aliases: dict[str, tuple[str, str]], builtins: set[str]) -> str:
    if not aliases:
        return "Nenhum atalho ainda. " + USAGE
    lines = ["| Atalho | Executa |", "|---|---|"]
    for name, (target, origin) in sorted(aliases.items()):
        mark = " 👥" if origin == "equipe" else ""
        shadow = " *(ignorado: já é um comando)*" if name in builtins else ""
        lines.append(f"| `{name}`{mark} | `{target}`{shadow} |")
    return "\n".join(lines) + "\n\n" + USAGE


@storage.importer("atalhos")
def import_file(db, data_dir: Path) -> int:
    path = data_dir / ALIASES_FILE.name
    if not storage.begin(db, path):
        return 0
    items = _read(path)
    with db.transaction() as tx:
        for name, target in items.items():
            tx.execute("INSERT INTO atalhos (analista, nome, comando) VALUES (%s, %s, %s) "
                       "ON CONFLICT (analista, nome) DO NOTHING", (db.analyst, name, target))
    storage.finish(db, path)
    return len(items)
