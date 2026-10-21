"""Lembretes de acompanhamento (`/lembrar 30m retornar ao cliente`).

Ficam em `data/lembretes.json` para sobreviver a reinícios. O agente (thread do
worker) grava; a bandeja (thread da GUI) confere de tempos em tempos e avisa.
Cada operação lê/grava o arquivo sob um lock, então as duas pontas podem usar
instâncias próprias do `ReminderStore`.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

REMINDERS_FILE = Path("data/lembretes.json")
_LOCK = threading.Lock()
_DURATION = re.compile(r"^(?:(\d+)\s*h)?\s*(?:(\d+)\s*(?:m|min)?)?$", re.IGNORECASE)
_CLOCK = re.compile(r"^(\d{1,2}):(\d{2})$")

USAGE = ("Uso: `/lembrar <quando> <texto>`. Quando: `30m`, `2h`, `1h30` ou um horário "
         "como `14:30`. Ex.: `/lembrar 30m retornar ao cliente do chamado 123`. Para repetir: "
         "`/lembrar todo dia 9:00 …`, `/lembrar dias úteis 9:00 …` ou `/lembrar toda segunda 9:00 …`")

WEEKDAYS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
_WEEKDAY_KEYS = {"segunda": 0, "terca": 1, "terça": 1, "quarta": 2, "quinta": 3, "sexta": 4,
                 "sabado": 5, "sábado": 5, "domingo": 6}
# repetição: "dia" (todo dia), "util" (segunda a sexta) ou "0".."6" (um dia da semana)
_REPEAT = re.compile(r"^(?:tod[oa]s?\s+(?:os\s+|as\s+)?(dias?|segundas?|ter[cç]as?|quartas?|quintas?|sextas?|"
                     r"s[aá]bados?|domingos?)(?:-feiras?)?|dias?\s+[uú]teis)\s+(\d{1,2}:\d{2})\s+(.+)$",
                     re.IGNORECASE)


def next_occurrence(repeat: str, hour: int, minute: int, after: datetime) -> datetime:
    """A próxima vez (depois de `after`) em que um lembrete recorrente toca."""
    day = after.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if day <= after:
        day += timedelta(days=1)
    for _ in range(8):
        if repeat == "dia" or (repeat == "util" and day.weekday() < 5) or \
                (repeat.isdigit() and day.weekday() == int(repeat)):
            return day
        day += timedelta(days=1)
    raise ValueError(f"repetição desconhecida: {repeat}")


def describe_repeat(repeat: str) -> str:
    if repeat == "dia":
        return "todo dia"
    if repeat == "util":
        return "dias úteis"
    if repeat.isdigit():
        name = WEEKDAYS[int(repeat)]
        return ("todo " if int(repeat) >= 5 else "toda ") + name
    return ""


def parse_repeat(arg: str) -> tuple[str, int, int, str] | None:
    """'toda segunda 9:00 texto' -> ('0', 9, 0, 'texto'); None se não for recorrente."""
    found = _REPEAT.match(arg.strip())
    if not found:
        return None
    word, clock, text = found.group(1), found.group(2), found.group(3)
    hour, minute = (int(n) for n in clock.split(":"))
    if hour > 23 or minute > 59:
        raise ValueError(f"horário inválido: {clock}")
    if word is None:
        return "util", hour, minute, text
    word = word.lower().rstrip("s") if word.lower() not in ("dias",) else "dia"
    if word in ("dia",):
        return "dia", hour, minute, text
    for key, index in _WEEKDAY_KEYS.items():
        if word.startswith(key):
            return str(index), hour, minute, text
    return None


@dataclass
class Reminder:
    id: int
    when: str   # ISO 8601, horário local
    text: str
    repeat: str = ""  # "" = uma vez; "dia", "util" ou "0".."6" (dia da semana)

    @property
    def due(self) -> datetime:
        return datetime.fromisoformat(self.when)


def parse_when(spec: str, now: datetime | None = None) -> datetime:
    """'30m', '2h', '1h30', '1h30m', '45min' ou '14:30' (se já passou: amanhã)."""
    now = now or datetime.now()
    spec = spec.strip().lower()
    clock = _CLOCK.match(spec)
    if clock:
        hour, minute = int(clock.group(1)), int(clock.group(2))
        if hour > 23 or minute > 59:
            raise ValueError(f"horário inválido: {spec}")
        due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return due if due > now else due + timedelta(days=1)
    duration = _DURATION.match(spec)
    if spec and duration and any(duration.groups()):
        if spec.isdigit():  # "30" sozinho = minutos
            minutes = int(spec)
        else:
            minutes = int(duration.group(1) or 0) * 60 + int(duration.group(2) or 0)
        if minutes <= 0:
            raise ValueError("o prazo precisa ser maior que zero")
        if minutes > 7 * 24 * 60:
            raise ValueError("prazo máximo de 7 dias")
        return now + timedelta(minutes=minutes)
    raise ValueError(f"não entendi o prazo `{spec}`")


class ReminderStore:
    def __init__(self, path: Path = REMINDERS_FILE) -> None:
        self.path = path

    def _read(self) -> list[Reminder]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return [Reminder(int(r["id"]), str(r["when"]), str(r["text"]), str(r.get("repeat", "")))
                    for r in data]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("Arquivo de lembretes ilegível (%s): %s", self.path, exc)
            return []

    def _write(self, items: list[Reminder]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps([asdict(r) for r in items], ensure_ascii=False, indent=1),
                       encoding="utf-8")
        tmp.replace(self.path)

    def add(self, when: datetime, text: str, repeat: str = "") -> Reminder:
        with _LOCK:
            items = self._read()
            reminder = Reminder(max((r.id for r in items), default=0) + 1,
                                when.isoformat(timespec="seconds"), text.strip(), repeat)
            items.append(reminder)
            self._write(items)
            return reminder

    def pending(self) -> list[Reminder]:
        with _LOCK:
            return sorted(self._read(), key=lambda r: r.due)

    def cancel(self, reminder_id: int) -> Reminder | None:
        with _LOCK:
            items = self._read()
            found = next((r for r in items if r.id == reminder_id), None)
            if found is not None:
                self._write([r for r in items if r.id != reminder_id])
            return found

    def pop_due(self, now: datetime | None = None) -> list[Reminder]:
        """Remove e devolve os lembretes vencidos (inclusive os perdidos com o app fechado).

        Os recorrentes tocam uma vez (mesmo que o app tenha ficado dias fechado) e voltam
        para a lista com a próxima ocorrência."""
        now = now or datetime.now()
        with _LOCK:
            items = self._read()
            due = [r for r in items if r.due <= now]
            if due:
                keep = [r for r in items if r.due > now]
                for r in due:
                    if r.repeat:
                        nxt = next_occurrence(r.repeat, r.due.hour, r.due.minute, now)
                        keep.append(Reminder(r.id, nxt.isoformat(timespec="seconds"), r.text, r.repeat))
                self._write(keep)
            return sorted(due, key=lambda r: r.due)


def _fmt(when: datetime, now: datetime) -> str:
    if when.date() == now.date():
        return f"hoje às {when:%H:%M}"
    if when.date() == (now + timedelta(days=1)).date():
        return f"amanhã às {when:%H:%M}"
    return f"{when:%d/%m às %H:%M}"


def create(store: ReminderStore, arg: str, now: datetime | None = None) -> str:
    """Trata `/lembrar <quando> <texto>` e devolve a resposta para o chat."""
    now = now or datetime.now()
    try:
        recurring = parse_repeat(arg)
    except ValueError as exc:
        return f"⚠ {exc}. {USAGE}"
    if recurring:
        repeat, hour, minute, text = recurring
        when = next_occurrence(repeat, hour, minute, now)
        reminder = store.add(when, text, repeat)
        return (f"🔁 Lembrete #{reminder.id} **{describe_repeat(repeat)} às {when:%H:%M}**: {reminder.text}\n\n"
                f"*O primeiro é {_fmt(when, now)}. Pare com `/lembretes cancelar {reminder.id}`.*")
    spec, _, text = arg.strip().partition(" ")
    if not spec or not text.strip():
        return USAGE
    try:
        when = parse_when(spec, now)
    except ValueError as exc:
        return f"⚠ {exc}. {USAGE}"
    reminder = store.add(when, text)
    return (f"⏰ Lembrete #{reminder.id} para **{_fmt(when, now)}**: {reminder.text}\n\n"
            "*Aviso na bandeja no horário. Veja ou cancele com `/lembretes`.*")


def report(store: ReminderStore, arg: str = "", now: datetime | None = None) -> str:
    """Trata `/lembretes` e `/lembretes cancelar <n>`."""
    now = now or datetime.now()
    words = arg.split()
    if words and words[0].lower() in ("cancelar", "remover", "apagar"):
        if len(words) < 2 or not words[1].lstrip("#").isdigit():
            return "Uso: `/lembretes cancelar <número>`"
        found = store.cancel(int(words[1].lstrip("#")))
        return (f"🗑 Lembrete #{found.id} cancelado: {found.text}" if found
                else f"Lembrete #{words[1].lstrip('#')} não existe (veja `/lembretes`).")
    items = store.pending()
    if not items:
        return "Nenhum lembrete pendente. " + USAGE
    lines = ["| # | Quando | Lembrete |", "|---|---|---|"]
    for r in items:
        again = f" 🔁 {describe_repeat(r.repeat)}" if r.repeat else ""
        lines.append(f"| {r.id} | {_fmt(r.due, now)}{again} | {r.text.replace('|', '/')} |")
    return "\n".join(lines) + "\n\nCancele com `/lembretes cancelar <número>`."
