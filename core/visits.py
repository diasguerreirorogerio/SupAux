"""Visitas presenciais (`/visita`, `/visitas`): agendar, lembrete antes, tempo no local e relatório.

    /visita Padaria Silva 22/12 14:00 trocar o servidor     agenda (lembrete 1 h antes, Configurações → Geral)
    /visita chegar [Padaria Silva]                          chegou no cliente: começa a contar o tempo
    /visita sair [o que foi feito]                          saiu: fecha o tempo no local e anota no cliente
    /visita cancelar 3                                      cancela a visita nº 3
    /visitas                                                próximas visitas, a de hoje e o tempo do mês

As visitas são da equipe: ficam no banco do SupAux (se houver), senão na pasta da equipe
(`visitas.json`), senão em `data/visitas.json`. O tempo no local entra no `/relatorio` do mês e
no banco de horas do cliente (`/horas`). Ao sair, uma nota comum do cliente registra a visita.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from core import hours_bank, notes

log = logging.getLogger(__name__)

FILE_NAME = "visitas.json"
LOCAL_FILE = Path("data") / FILE_NAME
STATE_KEY = "visitas"
TEAM_ANALYST = ""
DEFAULT_REMINDER_MIN = 60
MAX_VISIT_HOURS = 16  # chegada esquecida aberta não vira dias no local
USAGE = ("Uso: `/visita Padaria Silva 22/12 14:00 [motivo]` (agenda), `/visita chegar [cliente]`, "
         "`/visita sair [o que foi feito]`, `/visita cancelar <nº>` e `/visitas` (lista).")
_WHEN = re.compile(r"(?:(?P<word>hoje|amanh[ãa])|(?P<d>\d{1,2})/(?P<m>\d{1,2})(?:/(?P<y>\d{2,4}))?)\s+"
                   r"(?:às\s+|as\s+)?(?P<h>\d{1,2})(?::|h)(?P<min>\d{2})?", re.IGNORECASE)
_STAMP = "%Y-%m-%dT%H:%M"


@dataclass
class Visit:
    id: int
    client: str
    when: str           # agendada para (AAAA-MM-DDTHH:MM); "" = visita sem agendamento
    analyst: str
    reason: str = ""
    arrived: str = ""   # chegada
    left: str = ""      # saída
    canceled: bool = False

    @property
    def scheduled(self) -> datetime | None:
        return datetime.strptime(self.when, _STAMP) if self.when else None

    @property
    def start(self) -> datetime | None:
        return datetime.strptime(self.arrived, _STAMP) if self.arrived else None

    @property
    def end(self) -> datetime | None:
        return datetime.strptime(self.left, _STAMP) if self.left else None

    @property
    def seconds(self) -> int:
        if not self.start or not self.end:
            return 0
        return max(0, min(int((self.end - self.start).total_seconds()), MAX_VISIT_HOURS * 3600))

    @property
    def day(self) -> date | None:
        moment = self.start or self.scheduled
        return moment.date() if moment else None


class Store:
    def __init__(self, db=None, team_dir: Path | None = None, local: Path = LOCAL_FILE) -> None:
        self.db = db
        self.path = Path(team_dir) / FILE_NAME if team_dir else local

    def load(self) -> list[Visit]:
        if self.db is not None:
            from core import appdb

            try:
                raw = self.db.get_state(STATE_KEY, [], analyst=TEAM_ANALYST)
            except appdb.AppDbError as exc:
                log.warning("Visitas: banco do SupAux fora (%s)", exc)
                raw = []
        else:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                raw = []
            except (OSError, ValueError) as exc:
                log.warning("Visitas ilegíveis (%s): %s", self.path, exc)
                raw = []
        out = []
        for item in raw if isinstance(raw, list) else []:
            try:
                out.append(Visit(**{k: item[k] for k in Visit.__dataclass_fields__ if k in item}))
            except (TypeError, KeyError):
                continue
        return out

    def save(self, visits: list[Visit]) -> None:
        data = [asdict(v) for v in visits]
        if self.db is not None:
            self.db.set_state(STATE_KEY, data, analyst=TEAM_ANALYST)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)


def prune(visits: list[Visit], today: date, keep_days: int = 400) -> list[Visit]:
    limit = today - timedelta(days=keep_days)
    return [v for v in visits if (v.day or today) >= limit]


def _fmt(moment: datetime, now: datetime) -> str:
    if moment.date() == now.date():
        return f"hoje às {moment:%H:%M}"
    if moment.date() == now.date() + timedelta(days=1):
        return f"amanhã às {moment:%H:%M}"
    return f"{moment:%d/%m} às {moment:%H:%M}"


def parse_schedule(arg: str, now: datetime) -> tuple[str, datetime, str] | None:
    """'Padaria Silva 22/12 14:00 trocar o servidor' -> (cliente, quando, motivo)."""
    match = _WHEN.search(arg)
    if not match:
        return None
    client = arg[:match.start()].strip(" |-")
    reason = arg[match.end():].strip(" |-")
    if match.group("word"):
        day = now.date() + timedelta(days=0 if match.group("word").lower() == "hoje" else 1)
    else:
        year = int(match.group("y")) if match.group("y") else now.year
        year += 2000 if year < 100 else 0
        try:
            day = date(year, int(match.group("m")), int(match.group("d")))
        except ValueError:
            return None
        if not match.group("y") and day < now.date() - timedelta(days=30):
            day = day.replace(year=day.year + 1)
    hour, minute = int(match.group("h")), int(match.group("min") or 0)
    if hour > 23 or minute > 59 or not client:
        return None
    return client, datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute), reason


def month_seconds(visits: list[Visit], key: str) -> dict[str, int]:
    """{cliente: segundos no local} das visitas concluídas no mês ('2026-12')."""
    out: dict[str, int] = {}
    for v in visits:
        if not v.canceled and v.seconds and v.start and f"{v.start:%Y-%m}" == key:
            out[v.client] = out.get(v.client, 0) + v.seconds
    return out


def report_lines(visits: list[Visit], key: str) -> list[str]:
    done = [v for v in visits if not v.canceled and v.seconds and v.start and f"{v.start:%Y-%m}" == key]
    if not done:
        return []
    by_client = month_seconds(visits, key)
    total = sum(by_client.values())
    parts = ", ".join(f"{c} {hours_bank.describe(s / 60)}" for c, s in sorted(by_client.items(), key=lambda x: -x[1]))
    return ["", f"**Visitas presenciais:** {len(done)} ({hours_bank.describe(total / 60)} no local): {parts}"]


def client_line(visits: list[Visit], client: str, now: datetime) -> str:
    key = notes._fold(client)
    mine = [v for v in visits if notes._fold(v.client) == key and not v.canceled]
    upcoming = sorted((v for v in mine if v.scheduled and v.scheduled >= now and not v.arrived), key=lambda v: v.when)
    done = sorted((v for v in mine if v.left), key=lambda v: v.left)
    parts = []
    if upcoming:
        nxt = upcoming[0]
        parts.append(f"próxima {_fmt(nxt.scheduled, now)} com {nxt.analyst}" + (f" ({nxt.reason})" if nxt.reason else ""))
    if done:
        last = done[-1]
        parts.append(f"última em {last.start:%d/%m} ({hours_bank.describe(last.seconds / 60)} no local)")
    return f"🚗 **Visitas:** {'; '.join(parts)}." if parts else ""


def _find_open(visits: list[Visit], me: str) -> Visit | None:
    opened = [v for v in visits if v.arrived and not v.left and not v.canceled and v.analyst == me]
    return max(opened, key=lambda v: v.arrived) if opened else None


def command(arg: str, store: Store, me: str, book: notes.NoteBook | None = None, now: datetime | None = None,
            reminder_minutes: int = DEFAULT_REMINDER_MIN, add_reminder=None) -> str:
    """`add_reminder(quando, texto)` cria o lembrete antes da visita (no computador de quem agendou)."""
    now = (now or datetime.now()).replace(second=0, microsecond=0)
    arg = " ".join(arg.split())
    visits = store.load()
    words = arg.split()
    action = notes._fold(words[0]) if words else ""
    if not arg or action in ("lista", "listar"):
        return overview(visits, now, me)
    if action in ("chegar", "cheguei", "chegada", "entrar"):
        return _arrive(" ".join(words[1:]), visits, store, me, book, now)
    if action in ("sair", "sai", "saida", "terminar", "fim"):
        return _leave(" ".join(words[1:]), visits, store, me, book, now)
    if action in ("cancelar", "remover"):
        if len(words) < 2 or not words[1].lstrip("#").isdigit():
            return "Diga o número da visita: `/visita cancelar 3` (veja em `/visitas`)."
        number = int(words[1].lstrip("#"))
        target = next((v for v in visits if v.id == number and not v.canceled), None)
        if target is None:
            return f"Não há visita nº {number} em aberto. Veja em `/visitas`."
        target.canceled = True
        return _save(store, visits, now) or f"🚗 Visita nº {number} a **{target.client}** cancelada."
    parsed = parse_schedule(arg, now)
    if parsed is None:
        return USAGE
    client, when, reason = parsed
    if book is not None:
        known = book.names()
        match = [n for n in known if notes._fold(n) == notes._fold(client)] or notes.find_clients(client, known, limit=1)
        client = match[0] if match else client
    if when < now - timedelta(minutes=5):
        return f"⚠ {when:%d/%m %H:%M} já passou. Para registrar uma visita feita agora, use `/visita chegar {client}`."
    visit = Visit(max((v.id for v in visits), default=0) + 1, client, when.strftime(_STAMP), me, reason)
    visits.append(visit)
    problem = _save(store, visits, now)
    if problem:
        return problem
    reminder = ""
    if add_reminder is not None and reminder_minutes > 0:
        at = when - timedelta(minutes=reminder_minutes)
        if at > now:
            add_reminder(at, f"visita a {client} {_fmt(when, at)}" + (f": {reason}" if reason else ""))
            reminder = f" Lembrete {hours_bank.describe(reminder_minutes)} antes ({at:%d/%m %H:%M})."
    return (f"🚗 Visita nº {visit.id} a **{client}** agendada para **{_fmt(when, now)}**"
            + (f" ({reason})" if reason else "") + f".{reminder} Ao chegar: `/visita chegar`; ao sair: `/visita sair`.")


def _arrive(name: str, visits: list[Visit], store: Store, me: str, book, now: datetime) -> str:
    opened = _find_open(visits, me)
    if opened:
        return (f"Você já está numa visita a **{opened.client}** desde {opened.start:%H:%M}. "
                "Feche com `/visita sair` antes de começar outra.")
    today = [v for v in visits if v.analyst == me and not v.arrived and not v.canceled and v.scheduled
             and abs((v.scheduled - now).total_seconds()) <= 12 * 3600]
    if name:
        key = notes._fold(name)
        matches = [v for v in today if key in notes._fold(v.client)]
        target = matches[0] if matches else None
        client = target.client if target else name
        if target is None and book is not None:
            known = book.names()
            found = [n for n in known if notes._fold(n) == key] or notes.find_clients(name, known, limit=1)
            client = found[0] if found else name
    else:
        if len(today) != 1:
            return ("Diga em qual cliente você chegou: `/visita chegar Padaria Silva`."
                    if not today else "Você tem mais de uma visita por perto: `/visita chegar <cliente>`.")
        target, client = today[0], today[0].client
    if target is None:
        target = Visit(max((v.id for v in visits), default=0) + 1, client, "", me)
        visits.append(target)
    target.arrived = now.strftime(_STAMP)
    problem = _save(store, visits, now)
    return problem or (f"🚗 Chegada em **{target.client}** às {now:%H:%M}. O tempo no local está contando; "
                       "ao sair: `/visita sair [o que foi feito]`.")


def _leave(summary: str, visits: list[Visit], store: Store, me: str, book, now: datetime) -> str:
    opened = _find_open(visits, me)
    if opened is None:
        return "Nenhuma visita sua em andamento. Ao chegar no cliente: `/visita chegar <cliente>`."
    opened.left = now.strftime(_STAMP)
    if summary:
        opened.reason = summary if not opened.reason else f"{opened.reason}; {summary}"
    problem = _save(store, visits, now)
    if problem:
        return problem
    spent = hours_bank.describe(opened.seconds / 60)
    capped = " (limitado a 16 h: confira se a chegada ficou aberta)" if \
        (opened.end - opened.start).total_seconds() > MAX_VISIT_HOURS * 3600 else ""
    if book is not None:
        book.add(f"{opened.client} | visita presencial: {spent} no local ({opened.start:%H:%M} às {now:%H:%M})"
                 + (f", {summary}" if summary else ""))
    return (f"🚗 Visita a **{opened.client}** encerrada: **{spent} no local**{capped}. Ficou registrada nas notas do "
            "cliente e entra no `/relatorio` e no banco de horas (`/horas`).")


def overview(visits: list[Visit], now: datetime, me: str) -> str:
    active = [v for v in visits if not v.canceled]
    upcoming = sorted((v for v in active if v.scheduled and not v.arrived and v.scheduled >= now - timedelta(hours=2)),
                      key=lambda v: v.when)
    ongoing = [v for v in active if v.arrived and not v.left]
    key = f"{now:%Y-%m}"
    month = month_seconds(visits, key)
    if not upcoming and not ongoing and not month:
        return "Nenhuma visita agendada nem feita neste mês.\n\n" + USAGE
    lines = ["🚗 **Visitas presenciais**", ""]
    if ongoing:
        lines += [f"- **Agora:** {v.analyst} em **{v.client}** desde {v.start:%H:%M}" for v in ongoing]
        lines.append("")
    if upcoming:
        lines += ["| Nº | Quando | Cliente | Quem | Motivo |", "|---|---|---|---|---|"]
        for v in upcoming[:15]:
            who = f"{v.analyst} (você)" if v.analyst == me else v.analyst
            lines.append(f"| {v.id} | {_fmt(v.scheduled, now)} | {v.client.replace('|', '/')} | {who} | "
                         f"{(v.reason or '').replace('|', '/')} |")
        lines.append("")
    if month:
        total = sum(month.values())
        parts = ", ".join(f"{c} {hours_bank.describe(s / 60)}" for c, s in sorted(month.items(), key=lambda x: -x[1]))
        lines.append(f"**Tempo no local neste mês:** {hours_bank.describe(total / 60)} ({parts}).")
    return "\n".join(lines).rstrip()


def _save(store: Store, visits: list[Visit], now: datetime) -> str:
    try:
        store.save(prune(visits, now.date()))
    except Exception as exc:  # noqa: BLE001 - pasta ou banco fora: mostra no chat
        return f"⚠ Não foi possível gravar as visitas: {exc}"
    return ""
