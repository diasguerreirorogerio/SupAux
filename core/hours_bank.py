"""Banco de horas por cliente (`/horas`): horas contratadas no mês × tempo de atendimento.

As horas contratadas ficam numa nota comum do cliente (a nota mais nova vale):

    /horas Padaria Silva 10h        anota "banco de horas: 10h por mês"
    /horas Padaria Silva padrão     tira o banco de horas do cliente
    /horas Padaria Silva            quanto já foi usado neste mês
    /horas                          todos os clientes com banco de horas (`/horas anterior`: mês passado)

Escrever a nota à mão também vale: `/nota Padaria Silva | horas contratadas: 15h`.

O tempo usado é a soma dos atendimentos do mês que citam o cliente, medido como no `/relatorio`
(pausas de mais de 30 min não contam). Com o banco do SupAux, soma os atendimentos de toda a equipe
(só o tempo; o conteúdo das conversas não aparece para ninguém); sem ele, os deste computador.

O SupAux confere de hora em hora e avisa (chat, bandeja e celular, junto com os monitores) quando o
cliente passa de 80% das horas (Configurações → Geral) e quando estoura, uma vez cada por mês.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from core import notes, report

log = logging.getLogger(__name__)

ALERTED_FILE = Path("data/banco_horas_avisos.json")
DEFAULT_WARN_PERCENT = 80
CHECK_EVERY_S = 3600
MAX_HOURS = 744  # um mês inteiro
USAGE = ("Uso: `/horas Padaria Silva 10h` (horas contratadas por mês), `/horas Padaria Silva padrão` "
         "(tira), `/horas Padaria Silva` (quanto já usou) e `/horas` (todos; `/horas anterior` para o mês passado).")

_REMOVE_WORDS = ("padrão", "padrao", "remover", "nenhum", "sem", "zero")
_HOURS = re.compile(r"^\s*(?P<h>\d{1,3})\s*(?:h|hs|hora|horas)?\s*(?:(?P<m>\d{1,2})\s*(?:min|m)?)?\s*$", re.IGNORECASE)
_NOTE = re.compile(r"\b(?:banco\s+de\s+horas|horas\s+contratadas|pacote\s+de\s+horas)\b\s*:?\s*(?P<what>[^\n|;,]{1,25})",
                   re.IGNORECASE)


def parse_hours(text: str) -> int | None:
    """Minutos de "10h", "10", "7h30", "40 horas" (None se não for; até 744 h)."""
    match = _HOURS.match(str(text or ""))
    if not match:
        return None
    minutes = int(match.group("h")) * 60 + int(match.group("m") or 0)
    return minutes if 0 < minutes <= MAX_HOURS * 60 else None


def describe(minutes: int) -> str:
    hours, rest = divmod(int(round(minutes)), 60)
    if not hours:
        return f"{rest} min"
    return f"{hours}h{rest:02d}" if rest else f"{hours}h"


def parse_note(text: str) -> int | None:
    """Horas citadas na nota (minutos), 0 para "sem banco de horas" ou None se a nota não fala disso."""
    found = None
    for match in _NOTE.finditer(str(text)):
        what = match.group("what").strip()
        if any(what.lower().startswith(w) for w in _REMOVE_WORDS):
            found = 0
            continue
        words = what.replace("por mês", "").replace("por mes", "").replace("/mês", "").replace("/mes", "").split()
        for size in (3, 2, 1):
            minutes = parse_hours(" ".join(words[:size])) if len(words) >= size else None
            if minutes is not None:
                found = minutes
                break
    return found


@dataclass
class Contract:
    client: str
    minutes: int
    noted: str


def client_contract(book: notes.NoteBook, name: str) -> Contract | None:
    try:
        title, entries = book.load(name)
    except Exception:  # noqa: BLE001 - nota ilegível não derruba nada
        return None
    for when, text in reversed(entries):
        minutes = parse_note(text)
        if minutes is not None:
            return Contract(title or name, minutes, when) if minutes else None
    return None


def all_contracts(book: notes.NoteBook) -> list[Contract]:
    found = [c for c in (client_contract(book, n) for n in book.names()) if c]
    return sorted(found, key=lambda c: c.client.lower())


# ---------------------------------- uso no mês ---------------------------------- #
def month_texts(key: str, db=None, history_dir: Path = report.HISTORY_DIR) -> tuple[list[str], str]:
    """(textos das conversas do mês, de onde vieram). Com o banco do SupAux: a equipe toda."""
    if db is not None:
        from core import appdb

        year, month = (int(x) for x in key.split("-"))
        start = datetime(year, month, 1)
        end = datetime(year + (month == 12), month % 12 + 1, 1)
        try:
            rows = db.query("SELECT texto FROM conversas WHERE iniciada >= %s AND iniciada < %s", (start, end))
            return [r["texto"] for r in rows], "equipe"
        except appdb.AppDbError as exc:
            log.warning("Banco de horas: banco do SupAux fora (%s); usando os atendimentos deste computador", exc)
    from core import conversations as conv_store

    folder = conv_store.resolve(history_dir)
    texts = []
    for path in sorted(folder.glob(f"{key}-*.md")) if folder.exists() else []:
        try:
            texts.append(path.read_text(encoding="utf-8"))
        except OSError:
            continue
    return texts, "este computador"


def used_seconds(texts: list[str], clients: list[str]) -> dict[str, tuple[int, int]]:
    """{cliente: (segundos, atendimentos)} só dos clientes pedidos."""
    out: dict[str, list[int]] = {}
    for text in texts:
        client = report.client_of(text, clients)
        if client:
            row = out.setdefault(client, [0, 0])
            row[0] += report.active_seconds(text)
            row[1] += 1
    return {k: (v[0], v[1]) for k, v in out.items()}


@dataclass
class Usage:
    contract: Contract
    seconds: int
    count: int

    @property
    def percent(self) -> int:
        return round(100 * self.seconds / (self.contract.minutes * 60)) if self.contract.minutes else 0

    @property
    def icon(self) -> str:
        return "🔴" if self.percent >= 100 else "🟡" if self.percent >= DEFAULT_WARN_PERCENT else "🟢"


def usage(book: notes.NoteBook, key: str, db=None, history_dir: Path = report.HISTORY_DIR,
          extra: dict[str, int] | None = None) -> tuple[list[Usage], str]:
    """Uso de cada cliente com banco de horas no mês `key` ('2026-12'). `extra`: segundos de fora dos
    atendimentos (visitas presenciais), por cliente."""
    contracts = all_contracts(book)
    if not contracts:
        return [], ""
    texts, source = month_texts(key, db, history_dir)
    used = used_seconds(texts, [c.client for c in contracts])
    out = []
    for c in contracts:
        seconds, count = used.get(c.client, (0, 0))
        out.append(Usage(c, seconds + int((extra or {}).get(c.client, 0)), count))
    return out, source


def report_lines(items: list[Usage]) -> list[str]:
    """Bloco do /relatorio (vazio se ninguém tem banco de horas)."""
    if not items:
        return []
    ranked = sorted(items, key=lambda u: -u.percent)
    text = ", ".join(f"{u.contract.client} {describe(u.seconds / 60)} de {describe(u.contract.minutes)} "
                     f"({u.percent}%){' ⚠' if u.percent >= 100 else ''}" for u in ranked)
    return ["", f"**Banco de horas:** {text}"]


def client_line(book: notes.NoteBook, name: str, key: str, db=None, history_dir: Path = report.HISTORY_DIR,
                extra: dict[str, int] | None = None) -> str:
    contract = client_contract(book, name)
    if not contract:
        return ""
    items, _ = usage(book, key, db, history_dir, extra)
    item = next((u for u in items if u.contract.client == contract.client), None)
    if item is None:
        return ""
    return (f"{item.icon} **Banco de horas:** {describe(item.seconds / 60)} de {describe(contract.minutes)} "
            f"neste mês ({item.percent}%).")


# ---------------------------------- comando ---------------------------------- #
def _table(items: list[Usage], label: str, source: str) -> str:
    lines = [f"⏳ **Banco de horas, {label}** ({len(items)} cliente(s); tempo de {source})", "",
             "| Cliente | Contratado | Usado | Atendimentos | |", "|---|---|---|---|---|"]
    for u in sorted(items, key=lambda u: (-u.percent, u.contract.client.lower())):
        left = u.contract.minutes - u.seconds / 60
        situation = f"faltam {describe(left)}" if left > 0 else f"passou {describe(-left)}" if left < 0 else "no limite"
        lines.append(f"| {u.contract.client.replace('|', '/')} | {describe(u.contract.minutes)} | "
                     f"{describe(u.seconds / 60)} ({u.percent}%) | {u.count} | {u.icon} {situation} |")
    return "\n".join(lines)


def command(arg: str, book: notes.NoteBook, db=None, history_dir: Path = report.HISTORY_DIR,
            now: datetime | None = None, extra_for=None) -> str:
    """`extra_for(key)` -> {cliente: segundos} de fora dos atendimentos (visitas)."""
    now = now or datetime.now()
    arg = " ".join(arg.split())
    month_words = {"anterior", "passado", "mês passado", "mes passado"}
    if not arg or arg.lower() in month_words:
        key = report.parse_month("anterior" if arg else "", now)
        items, source = usage(book, key, db, history_dir, extra_for(key) if extra_for else None)
        if not items:
            return "Nenhum cliente com banco de horas.\n\n" + USAGE
        return _table(items, report.month_label(key), source)
    words = arg.split()
    minutes, name_words = None, words
    known = book.names()
    is_client = any(notes._fold(n) == notes._fold(arg) for n in known)
    for size in (2, 1):
        if not is_client and len(words) > size:
            tail = " ".join(words[-size:])
            if tail.lower() in _REMOVE_WORDS:
                minutes, name_words = 0, words[:-size]
                break
            parsed = parse_hours(tail)
            if parsed is not None:
                minutes, name_words = parsed, words[:-size]
                break
    name = " ".join(name_words).strip(" |")
    if minutes is None:
        match = notes.find_clients(name, known, limit=1) or [n for n in known if n.lower() == name.lower()]
        contract = client_contract(book, match[0]) if match else None
        if not contract:
            return f"**{name}** não tem banco de horas.\n\n" + USAGE
        key = f"{now:%Y-%m}"
        items, source = usage(book, key, db, history_dir, extra_for(key) if extra_for else None)
        item = next(u for u in items if u.contract.client == contract.client)
        left = contract.minutes - item.seconds / 60
        rest = f"faltam **{describe(left)}**" if left > 0 else f"**passou {describe(-left)}** do contratado"
        return (f"{item.icon} **{contract.client}**: {describe(item.seconds / 60)} de {describe(contract.minutes)} "
                f"em {report.month_label(key)} ({item.percent}%, {item.count} atendimento(s)); {rest}. "
                f"Tempo de {source}; contrato anotado em {contract.noted}.")
    if not name:
        return USAGE
    text = f"banco de horas: {describe(minutes)} por mês" if minutes else "banco de horas: sem"
    result = book.add(f"{name} | {text}")
    if result.startswith("⚠"):
        return result
    if minutes:
        return (f"⏳ Banco de **{describe(minutes)} por mês** anotado para **{name}**. O `/horas`, o `/cliente` e o "
                "`/relatorio` mostram o uso, e o SupAux avisa perto do limite e quando estourar.")
    return f"⏳ **{name}** não tem mais banco de horas."


# ---------------------------------- avisos ---------------------------------- #
class Watch:
    """Avisa uma vez por cliente e mês: passou de X% e estourou. O que já avisou fica em arquivo."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or ALERTED_FILE
        self._last_check = 0.0

    def _load(self) -> set[str]:
        try:
            return set(json.loads(self.path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return set()
        except (OSError, ValueError, TypeError) as exc:
            log.warning("Avisos do banco de horas ilegíveis (%s): %s", self.path, exc)
            return set()

    def _save(self, keys: set[str]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(sorted(keys), ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            log.warning("Não foi possível gravar os avisos do banco de horas: %s", exc)

    def run_due(self, book: notes.NoteBook, percent: int, db=None, history_dir: Path = report.HISTORY_DIR,
                now: datetime | None = None, clock: float | None = None, extra_for=None) -> list[str]:
        clock = time.monotonic() if clock is None else clock
        if percent <= 0 or (self._last_check and clock - self._last_check < CHECK_EVERY_S):
            return []
        self._last_check = clock
        now = now or datetime.now()
        key = f"{now:%Y-%m}"
        try:
            items, _ = usage(book, key, db, history_dir, extra_for(key) if extra_for else None)
        except Exception:  # noqa: BLE001 - aviso nunca derruba os monitores
            log.warning("Falha ao conferir o banco de horas", exc_info=True)
            return []
        if not items:
            return []
        sent = self._load()
        out = []
        for u in items:
            base = f"{notes._fold(u.contract.client)}|{key}|"
            if u.percent >= 100 and base + "100" not in sent:
                sent.update({base + "100", base + "near"})
                out.append(f"🔴 **{u.contract.client} estourou o banco de horas**: {describe(u.seconds / 60)} de "
                           f"{describe(u.contract.minutes)} em {report.month_label(key)}. Combine com o cliente "
                           "as horas extras; veja todos com `/horas`.")
            elif min(percent, 99) <= u.percent < 100 and base + "near" not in sent:
                sent.add(base + "near")
                out.append(f"🟡 **{u.contract.client} já usou {u.percent}% do banco de horas**: "
                           f"{describe(u.seconds / 60)} de {describe(u.contract.minutes)} neste mês.")
        if out:
            self._save(sent)
        return out
