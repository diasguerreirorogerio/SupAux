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

from core import appdb, storage

log = logging.getLogger(__name__)

REMINDERS_FILE = Path("data/lembretes.json")
_LOCK = threading.Lock()
_RECENT: list[Reminder] = []  # os últimos que tocaram nesta execução (para o /adiar)
SNOOZE = "10m"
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
    conversation: str = ""  # conversa em que foi criado (AAAA-MM-DD_HHMMSS), para retomar quando tocar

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
    """Lembretes do analista: no banco do SupAux quando há um (e o caminho não foi escolhido), senão no arquivo.

    Se o banco cair no meio do uso, os lembretes novos vão para o arquivo (nada se perde) e entram no banco
    com `/armazenamento migrar`."""

    def __init__(self, path: Path | None = None, db=None) -> None:
        self.path = path or REMINDERS_FILE
        self._db_fixed = db
        self._use_default_db = path is None or path == REMINDERS_FILE

    @property
    def db(self):
        if self._db_fixed is not None:
            return self._db_fixed
        return appdb.current() if self._use_default_db else None

    # ------------------------------- arquivo ------------------------------- #
    def _read(self) -> list[Reminder]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return [Reminder(int(r["id"]), str(r["when"]), str(r["text"]), str(r.get("repeat", "")),
                             str(r.get("conversation", ""))) for r in data]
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

    # -------------------------------- banco -------------------------------- #
    @staticmethod
    def _row(row: dict) -> Reminder:
        return Reminder(int(row["numero"]), row["quando"].isoformat(timespec="seconds"),
                        row["texto"], row["repeticao"], row.get("conversa", "") or "")

    def _db_add(self, db, when: datetime, text: str, repeat: str, conversation: str = "") -> Reminder:
        with db.transaction() as tx:
            tx.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("lembretes:" + db.analyst,))
            row = tx.one("INSERT INTO lembretes (analista, numero, quando, texto, repeticao, conversa) "
                         "SELECT %(a)s, coalesce(max(numero), 0) + 1, %(q)s, %(t)s, %(r)s, %(c)s "
                         "FROM lembretes WHERE analista = %(a)s RETURNING *",
                         {"a": db.analyst, "q": when.replace(microsecond=0), "t": text.strip(), "r": repeat,
                          "c": conversation})
        return self._row(row)

    def _db_pop_due(self, db, now: datetime) -> list[Reminder]:
        with db.transaction() as tx:
            rows = tx.query("SELECT * FROM lembretes WHERE analista = %s AND quando <= %s "
                            "ORDER BY quando FOR UPDATE", (db.analyst, now))
            due = [self._row(r) for r in rows]
            for r in due:
                if r.repeat:
                    nxt = next_occurrence(r.repeat, r.due.hour, r.due.minute, now)
                    tx.execute("UPDATE lembretes SET quando = %s WHERE analista = %s AND numero = %s",
                               (nxt, db.analyst, r.id))
                else:
                    tx.execute("DELETE FROM lembretes WHERE analista = %s AND numero = %s", (db.analyst, r.id))
        return due

    # ------------------------------ operações ------------------------------ #
    def add(self, when: datetime, text: str, repeat: str = "", conversation: str = "") -> Reminder:
        db = self.db
        if db is not None:
            try:
                return self._db_add(db, when, text, repeat, conversation)
            except appdb.AppDbError as exc:
                log.warning("Lembrete gravado em arquivo (banco indisponível): %s", exc)
        with _LOCK:
            items = self._read()
            reminder = Reminder(max((r.id for r in items), default=0) + 1,
                                when.isoformat(timespec="seconds"), text.strip(), repeat, conversation)
            items.append(reminder)
            self._write(items)
            return reminder

    def pending(self) -> list[Reminder]:
        db = self.db
        if db is not None:
            try:
                rows = db.query("SELECT * FROM lembretes WHERE analista = %s ORDER BY quando, numero",
                                (db.analyst,))
                return [self._row(r) for r in rows]
            except appdb.AppDbError as exc:
                log.warning("Lembretes do banco indisponíveis: %s", exc)
        with _LOCK:
            return sorted(self._read(), key=lambda r: r.due)

    def cancel(self, reminder_id: int) -> Reminder | None:
        db = self.db
        if db is not None:
            try:
                row = db.one("DELETE FROM lembretes WHERE analista = %s AND numero = %s RETURNING *",
                             (db.analyst, reminder_id))
                return self._row(row) if row else None
            except appdb.AppDbError as exc:
                log.warning("Não foi possível cancelar no banco: %s", exc)
        with _LOCK:
            items = self._read()
            found = next((r for r in items if r.id == reminder_id), None)
            if found is not None:
                self._write([r for r in items if r.id != reminder_id])
            return found

    def reschedule(self, reminder_id: int, when: datetime) -> Reminder | None:
        """Muda o horário de um lembrete pendente (`/adiar <nº>`). None se ele não existe."""
        db = self.db
        if db is not None:
            try:
                row = db.one("UPDATE lembretes SET quando = %s WHERE analista = %s AND numero = %s RETURNING *",
                             (when.replace(microsecond=0), db.analyst, reminder_id))
                return self._row(row) if row else None
            except appdb.AppDbError as exc:
                log.warning("Não foi possível adiar no banco: %s", exc)
        with _LOCK:
            items = self._read()
            found = next((r for r in items if r.id == reminder_id), None)
            if found is None:
                return None
            found.when = when.isoformat(timespec="seconds")
            self._write(items)
            return found

    def pop_due(self, now: datetime | None = None) -> list[Reminder]:
        """Remove e devolve os lembretes vencidos (inclusive os perdidos com o app fechado).

        Os recorrentes tocam uma vez (mesmo que o app tenha ficado dias fechado) e voltam
        para a lista com a próxima ocorrência."""
        now = now or datetime.now()
        db = self.db
        due: list[Reminder] = []
        if db is not None:
            try:
                due = self._db_pop_due(db, now)
            except appdb.AppDbError as exc:
                log.warning("Lembretes do banco indisponíveis: %s", exc)
        with _LOCK:  # os que ficaram em arquivo (banco fora do ar) também tocam
            items = self._read()
            late = [r for r in items if r.due <= now]
            if late:
                keep = [r for r in items if r.due > now]
                for r in late:
                    if r.repeat:
                        nxt = next_occurrence(r.repeat, r.due.hour, r.due.minute, now)
                        keep.append(Reminder(r.id, nxt.isoformat(timespec="seconds"), r.text, r.repeat))
                self._write(keep)
        fired = sorted(due + late, key=lambda r: r.due)
        if fired:
            with _LOCK:  # para o /adiar (a bandeja dispara, o chat adia: mesmo processo)
                _RECENT[:] = (_RECENT + [Reminder(r.id, r.when, r.text, "", r.conversation) for r in fired])[-10:]
        return fired


def last_fired() -> Reminder | None:
    with _LOCK:
        return _RECENT[-1] if _RECENT else None


@storage.importer("lembretes")
def import_file(db, data_dir: Path) -> int:
    """data/lembretes.json -> tabela lembretes (o arquivo importado vai para data/importados/)."""
    path = data_dir / REMINDERS_FILE.name
    if not storage.begin(db, path):
        return 0
    items = ReminderStore(path)._read()
    with db.transaction() as tx:
        tx.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("lembretes:" + db.analyst,))
        number = tx.one("SELECT coalesce(max(numero), 0) AS n FROM lembretes WHERE analista = %s",
                        (db.analyst,))["n"]
        for r in items:
            number += 1
            tx.execute("INSERT INTO lembretes (analista, numero, quando, texto, repeticao, conversa) "
                       "VALUES (%s, %s, %s, %s, %s, %s)",
                       (db.analyst, number, r.due, r.text, r.repeat, r.conversation))
    storage.finish(db, path)
    return len(items)


def _fmt(when: datetime, now: datetime) -> str:
    if when.date() == now.date():
        return f"hoje às {when:%H:%M}"
    if when.date() == (now + timedelta(days=1)).date():
        return f"amanhã às {when:%H:%M}"
    return f"{when:%d/%m às %H:%M}"


def create(store: ReminderStore, arg: str, now: datetime | None = None, conversation: str = "") -> str:
    """Trata `/lembrar <quando> <texto>` e devolve a resposta para o chat.

    `conversation`: a conversa em andamento; quando o lembrete tocar, o aviso oferece retomá-la."""
    now = now or datetime.now()
    try:
        recurring = parse_repeat(arg)
    except ValueError as exc:
        return f"⚠ {exc}. {USAGE}"
    if recurring:
        repeat, hour, minute, text = recurring
        when = next_occurrence(repeat, hour, minute, now)
        reminder = store.add(when, text, repeat, conversation)
        return (f"🔁 Lembrete #{reminder.id} **{describe_repeat(repeat)} às {when:%H:%M}**: {reminder.text}\n\n"
                f"*O primeiro é {_fmt(when, now)}. Pare com `/lembretes cancelar {reminder.id}`.*")
    spec, _, text = arg.strip().partition(" ")
    if not spec or not text.strip():
        return USAGE
    try:
        when = parse_when(spec, now)
    except ValueError as exc:
        return f"⚠ {exc}. {USAGE}"
    reminder = store.add(when, text, conversation=conversation)
    linked = " Quando tocar, dá para retomar esta conversa." if conversation else ""
    return (f"⏰ Lembrete #{reminder.id} para **{_fmt(when, now)}**: {reminder.text}\n\n"
            f"*Aviso na bandeja no horário. Veja ou cancele com `/lembretes`.{linked}*")


def fired_message(reminder: Reminder, now: datetime | None = None) -> str:
    """O aviso no chat quando o lembrete toca (com o atalho para adiar e para retomar a conversa)."""
    now = now or datetime.now()
    late = now - reminder.due
    suffix = f" (era para {reminder.due:%H:%M})" if late.total_seconds() > 120 else ""
    lines = [f"⏰ **Lembrete:** {reminder.text}{suffix}"]
    tip = f"*Adiar: `/adiar {SNOOZE}`"
    if reminder.conversation:
        tip += f" · retomar o atendimento: `/continuar {reminder.conversation}`"
    lines.append(tip + "*")
    return "\n\n".join(lines)


def postpone(store: ReminderStore, arg: str, now: datetime | None = None) -> str:
    """`/adiar [nº] [quando]`: sem número, adia o último que tocou (10 min se não disser quanto).

    Com número, muda um pendente da lista do `/lembretes`: `/adiar 3 1h` (1 hora depois do horário
    dele) ou `/adiar 3 16:00`."""
    now = now or datetime.now()
    words = arg.split()
    usage = ("Uso: `/adiar` (o último lembrete que tocou, mais 10 min), `/adiar 30m`, `/adiar 14:30` "
             "ou `/adiar #<nº> [quando]` para um pendente do `/lembretes` (ex.: `/adiar #3 1h`).")
    if words and words[0].lstrip("#").isdigit() and (words[0].startswith("#") or len(words) > 1):
        number, spec = int(words[0].lstrip("#")), (words[1] if len(words) > 1 else SNOOZE)
        pending = next((r for r in store.pending() if r.id == number), None)
        if pending is None:
            return f"Lembrete #{number} não existe (veja `/lembretes`)."
        try:
            when = parse_when(spec, pending.due if pending.due > now else now)
        except ValueError as exc:
            return f"⚠ {exc}. {usage}"
        moved = store.reschedule(number, when)
        return f"⏰ Lembrete #{number} adiado para **{_fmt(when, now)}**: {moved.text if moved else pending.text}"
    spec = words[0] if words else SNOOZE
    last = last_fired()
    if last is None:
        return "Nenhum lembrete tocou ainda nesta sessão. " + usage
    try:
        when = parse_when(spec, now)
    except ValueError as exc:
        return f"⚠ {exc}. {usage}"
    again = store.add(when, last.text, conversation=last.conversation)
    with _LOCK:
        if _RECENT and _RECENT[-1] is last:
            _RECENT.pop()  # o mesmo aviso não é adiado duas vezes sem querer
    return f"😴 Adiado para **{_fmt(when, now)}** (lembrete #{again.id}): {again.text}"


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
        again = (f" 🔁 {describe_repeat(r.repeat)}" if r.repeat else "") + (" ↩" if r.conversation else "")
        lines.append(f"| {r.id} | {_fmt(r.due, now)}{again} | {r.text.replace('|', '/')} |")
    return "\n".join(lines) + "\n\nCancele com `/lembretes cancelar <número>`."
