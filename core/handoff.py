"""Caixa de entrada da equipe: passar atendimento e lembrar um colega.

    /passar maria  <recado>                    envia o resumo do atendimento para a Maria
    /lembrar-para maria 15h retornar ao cliente  lembrete que toca no computador dela
    /recebidos [nº | limpar]                   o que colegas enviaram para mim

Tudo passa pela pasta da equipe: `caixa/<destinatário>/<data>_<remetente>.json`. Cada
envio é um arquivo novo (nunca duas pessoas escrevem no mesmo arquivo) e quem recebe
move para `caixa/<destinatário>/lidos/` ao ler.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from core.team import _slug

log = logging.getLogger(__name__)

INBOX = "caixa"
READ_DIR = "lidos"
KIND_ATTENDANCE = "atendimento"
KIND_REMINDER = "lembrete"
MAX_TEXT = 8000
SHOWN = 15


@dataclass
class Item:
    path: Path
    sender: str
    when: str
    kind: str
    text: str
    due: str = ""  # lembrete: "dd/mm/aaaa hh:mm"

    @property
    def due_dt(self) -> datetime | None:
        try:
            return datetime.strptime(self.due, "%d/%m/%Y %H:%M")
        except ValueError:
            return None


def _folder(team_dir: Path, recipient: str) -> Path:
    return Path(team_dir) / INBOX / _slug(recipient)


def known_analysts(team_dir: Path) -> set[str]:
    """Quem já usou o SupAux com esta pasta (auditoria, notas e caixa de entrada)."""
    base = Path(team_dir)
    names: set[str] = set()
    try:
        names |= {p.name.rsplit("_", 1)[0] for p in (base / "auditoria").glob("*.jsonl")}
        names |= {p.stem for p in (base / "notas").glob("*/*.md")}
        names |= {p.name for p in (base / INBOX).iterdir() if p.is_dir()}
    except OSError:
        pass
    return {_slug(n) for n in names if n}


def send(team_dir: Path, sender: str, recipient: str, kind: str, text: str,
         due: datetime | None = None, now: datetime | None = None) -> Path:
    """Grava o envio como um arquivo novo; levanta OSError se a pasta não estiver acessível."""
    now = now or datetime.now()
    folder = _folder(team_dir, recipient)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{now:%Y%m%d_%H%M%S}_{_slug(sender)}"
    path, n = folder / f"{stem}.json", 2
    while path.exists():
        path = folder / f"{stem}_{n}.json"
        n += 1
    payload = {"de": _slug(sender), "quando": f"{now:%d/%m/%Y %H:%M}", "tipo": kind,
               "texto": text.strip()[:MAX_TEXT],
               "para_quando": f"{due:%d/%m/%Y %H:%M}" if due else ""}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)  # o destinatário nunca vê arquivo pela metade
    return path


def pending(team_dir: Path | None, me: str) -> list[Item]:
    """Itens ainda não lidos para `me`, do mais antigo para o mais novo."""
    if team_dir is None:
        return []
    folder = _folder(team_dir, me)
    try:
        files = sorted(folder.glob("*.json"))
    except OSError:
        return []
    items = []
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            items.append(Item(path, str(data["de"]), str(data["quando"]),
                              str(data.get("tipo", KIND_ATTENDANCE)), str(data["texto"]),
                              str(data.get("para_quando", ""))))
        except (OSError, ValueError, KeyError, TypeError):
            continue  # arquivo ilegível ou ainda sendo gravado
    return items


def mark_read(item: Item) -> None:
    target = item.path.parent / READ_DIR
    try:
        target.mkdir(exist_ok=True)
        os.replace(item.path, target / item.path.name)
    except OSError:
        log.warning("Não foi possível arquivar %s", item.path, exc_info=True)


def kind_label(item: Item) -> str:
    return "⏰ lembrete" if item.kind == KIND_REMINDER else "📨 atendimento"


def notice(items: list[Item]) -> str:
    """Aviso curto de abertura ('' sem itens)."""
    if not items:
        return ""
    senders = sorted({i.sender for i in items})
    return (f"📨 Você tem **{len(items)}** item(ns) de colegas ({', '.join(senders)}). "
            "Veja com `/recebidos`.")


def inbox_report(team_dir: Path | None, me: str, arg: str = "") -> str:
    """`/recebidos [nº | limpar]`."""
    if team_dir is None:
        return ("A caixa de entrada usa a pasta da equipe, que não está configurada "
                "(Configurações → IA / RAG → Pasta da equipe).")
    items = pending(team_dir, me)[::-1]  # mais recentes primeiro
    arg = arg.strip().lower()
    if not items:
        return "Nada novo na sua caixa de entrada. Colegas enviam com `/passar` e `/lembrar-para`."
    if arg in ("limpar", "tudo", "lidos"):
        for item in items:
            mark_read(item)
        return f"🧹 {len(items)} item(ns) marcado(s) como lido(s)."
    if arg.isdigit():
        n = int(arg)
        if not 1 <= n <= len(items):
            return f"Não há o item nº {n}. Veja a lista com `/recebidos`."
        item = items[n - 1]
        mark_read(item)
        extra = f" — para {item.due}" if item.due else ""
        return (f"**{kind_label(item).capitalize()} de {item.sender}** em {item.when}{extra} "
                f"(marcado como lido):\n\n{item.text}")
    lines = [f"**Caixa de entrada** ({len(items)} não lido(s)) — `/recebidos <nº>` abre e "
             "marca como lido, `/recebidos limpar` marca todos:", "",
             "| Nº | De | Quando | Tipo | Início |", "|---|---|---|---|---|"]
    for i, item in enumerate(items[:SHOWN], 1):
        start = " ".join(item.text.split())
        start = start if len(start) <= 60 else start[:60].rstrip() + "…"
        lines.append(f"| {i} | {item.sender} | {item.when} | {kind_label(item)} | "
                     f"{start.replace('|', '¦')} |")
    return "\n".join(lines)
