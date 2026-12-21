"""Escala de plantão (`/plantao`): quem atende fora do horário, e só essa pessoa recebe os avisos no celular.

    /plantao                         quem está de plantão hoje e nos próximos 7 dias
    /plantao 24/12 ana               ana no dia 24/12 (ou `hoje`, `amanhã`)
    /plantao 24/12 a 31/12 joao      joao do dia 24 ao dia 31
    /plantao sábado maria            maria em todo sábado (vale quando o dia não tem escala própria)
    /plantao eu                      você hoje
    /plantao remover 24/12           tira o dia (ou `remover sábado`)

A escala é da equipe: fica no banco do SupAux (se houver), senão na pasta da equipe
(`escala_plantao.json`), senão em `data/escala_plantao.json`. Os nomes são os do `/quem`.

Fora do horário de atendimento (Configurações → Celular, padrão `seg-sex 08:00-18:00`), os avisos de
monitores, da SEFAZ, dos certificados e os recados da equipe só vão para o celular de quem está de
plantão naquele dia. Lembretes pessoais continuam indo para o celular de quem criou. Dia sem
ninguém na escala: nada muda, todo mundo recebe, como antes.
"""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from datetime import date, datetime, time, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

FILE_NAME = "escala_plantao.json"
LOCAL_FILE = Path("data") / FILE_NAME
STATE_KEY = "escala_plantao"
TEAM_ANALYST = ""  # estado da equipe no banco do SupAux (não é de nenhum analista)
DEFAULT_HOURS = "seg-sex 08:00-18:00"
PERSONAL_EVENTS = {"lembretes"}  # lembrete é de quem criou: vai sempre para o próprio celular
WEEKDAYS = ["seg", "ter", "qua", "qui", "sex", "sab", "dom"]
WEEKDAY_NAMES = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
USAGE = ("Uso: `/plantao 24/12 ana` (ou `hoje`, `amanhã`), `/plantao 24/12 a 31/12 joao`, "
         "`/plantao sábado maria` (todo sábado), `/plantao eu` (você hoje), `/plantao remover 24/12` "
         "e `/plantao` para ver a escala.")


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text).lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def _slug(text: str) -> str:
    from core.team import _slug as team_slug

    return team_slug(text)


# --------------------------------- horário --------------------------------- #
def _weekday(token: str) -> int | None:
    token = _fold(token).strip(".")[:3]
    return WEEKDAYS.index(token) if token in WEEKDAYS else None


def parse_hours(spec: str) -> list[tuple[set[int], time, time]]:
    """"seg-sex 08:00-18:00; sab 08:00-12:00" -> [({0..4}, 8:00, 18:00), ({5}, 8:00, 12:00)].

    Partes que não dá para entender são ignoradas; vazio = sem horário (o dia todo é "fora")."""
    out = []
    for part in re.split(r"[;\n]", str(spec or "")):
        match = re.match(r"^\s*([a-zçáé]{3,})\.?(?:\s*(?:-|a|até)\s*([a-zçáé]{3,})\.?)?\s+"
                         r"(\d{1,2})(?::(\d{2}))?h?\s*(?:-|a|às|as)\s*(\d{1,2})(?::(\d{2}))?h?\s*$",
                         _fold(part))
        if not match:
            continue
        first, last = _weekday(match.group(1)), _weekday(match.group(2) or match.group(1))
        if first is None or last is None:
            continue
        days = set(range(first, last + 1)) if first <= last else set(range(first, 7)) | set(range(0, last + 1))
        try:
            start = time(int(match.group(3)), int(match.group(4) or 0))
            end = time(int(match.group(5)) % 24, int(match.group(6) or 0))
        except ValueError:
            continue
        out.append((days, start, end))
    return out


def within_hours(now: datetime, spec: str) -> bool:
    for days, start, end in parse_hours(spec):
        if now.weekday() in days and start <= now.time() < (end if end > start else time(23, 59, 59)):
            return True
    return False


# --------------------------------- escala --------------------------------- #
class Schedule:
    """{"dias": {"2026-12-24": "ana"}, "semana": {"5": "maria"}}"""

    def __init__(self, days: dict | None = None, weekly: dict | None = None) -> None:
        self.days: dict[str, str] = dict(days or {})
        self.weekly: dict[str, str] = dict(weekly or {})

    @classmethod
    def from_json(cls, data) -> "Schedule":
        if not isinstance(data, dict):
            return cls()
        days = {k: _slug(v) for k, v in (data.get("dias") or {}).items() if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(k)) and v}
        weekly = {str(k): _slug(v) for k, v in (data.get("semana") or {}).items() if str(k) in "0123456" and v}
        return cls(days, weekly)

    def to_json(self) -> dict:
        return {"dias": dict(sorted(self.days.items())), "semana": dict(sorted(self.weekly.items()))}

    def who(self, day: date) -> str:
        return self.days.get(day.isoformat()) or self.weekly.get(str(day.weekday()), "")

    def prune(self, today: date, keep_days: int = 60) -> None:
        """Dias que já passaram há muito tempo saem da escala."""
        limit = (today - timedelta(days=keep_days)).isoformat()
        self.days = {k: v for k, v in self.days.items() if k >= limit}


class Store:
    """Onde a escala mora: banco do SupAux, pasta da equipe ou arquivo local."""

    def __init__(self, db=None, team_dir: Path | None = None, local: Path = LOCAL_FILE) -> None:
        self.db = db
        self.shared = bool(team_dir)
        self.path = Path(team_dir) / FILE_NAME if team_dir else local

    @property
    def where(self) -> str:
        if self.db is not None:
            return "banco do SupAux (a equipe toda vê)"
        return "pasta da equipe" if self.shared else "este computador (configure a pasta da equipe para todos verem)"

    def load(self) -> Schedule:
        if self.db is not None:
            from core import appdb

            try:
                return Schedule.from_json(self.db.get_state(STATE_KEY, {}, analyst=TEAM_ANALYST))
            except appdb.AppDbError as exc:
                log.warning("Escala de plantão: banco do SupAux fora (%s)", exc)
                return Schedule()
        try:
            return Schedule.from_json(json.loads(self.path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return Schedule()
        except (OSError, ValueError) as exc:
            log.warning("Escala de plantão ilegível (%s): %s", self.path, exc)
            return Schedule()

    def save(self, schedule: Schedule) -> None:
        """Levanta OSError ou AppDbError (o comando mostra o erro)."""
        if self.db is not None:
            self.db.set_state(STATE_KEY, schedule.to_json(), analyst=TEAM_ANALYST)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(schedule.to_json(), ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)


# --------------------------------- avisos --------------------------------- #
def phone_allowed(event: str, now: datetime, hours_spec: str, schedule: Schedule, me: str) -> bool:
    """Este aviso pode ir para o meu celular agora? Fora do horário, só para quem está de plantão."""
    if event in PERSONAL_EVENTS or within_hours(now, hours_spec):
        return True
    on_duty = schedule.who(now.date())
    return not on_duty or on_duty == _slug(me)


# --------------------------------- comando --------------------------------- #
def _parse_day(token: str, today: date) -> date | None:
    token = _fold(token)
    if token == "hoje":
        return today
    if token in ("amanha", "amanhã"):
        return today + timedelta(days=1)
    match = re.fullmatch(r"(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", token)
    if not match:
        return None
    day, month = int(match.group(1)), int(match.group(2))
    year = int(match.group(3)) if match.group(3) else today.year
    year += 2000 if year < 100 else 0
    try:
        found = date(year, month, day)
    except ValueError:
        return None
    if not match.group(3) and found < today - timedelta(days=30):  # "05/01" em dezembro é do ano que vem
        found = found.replace(year=year + 1)
    return found


def _label(day: date, today: date) -> str:
    name = WEEKDAY_NAMES[day.weekday()]
    if day == today:
        return f"hoje ({name}, {day:%d/%m})"
    if day == today + timedelta(days=1):
        return f"amanhã ({name}, {day:%d/%m})"
    return f"{name}, {day:%d/%m}"


def overview(schedule: Schedule, today: date, hours_spec: str, where: str, me: str) -> str:
    rows = ["| Dia | De plantão |", "|---|---|"]
    for n in range(8):
        day = today + timedelta(days=n)
        who = schedule.who(day)
        mark = " (você)" if who and who == _slug(me) else ""
        rows.append(f"| {_label(day, today)} | {who + mark if who else '—'} |")
    weekly = ", ".join(f"{WEEKDAY_NAMES[int(k)]}: {v}" for k, v in sorted(schedule.weekly.items()))
    hours = hours_spec.strip() or "nenhum (o dia todo conta como fora do horário)"
    lines = [f"🚨 **Escala de plantão** (guardada no {where})", "", *rows, ""]
    if weekly:
        lines.append(f"**Toda semana:** {weekly}.")
    lines.append(f"**Horário de atendimento:** {hours}. Fora dele, avisos de monitores, SEFAZ, certificados e "
                 "recados da equipe só vão para o celular de quem está de plantão (dia sem ninguém: todos recebem).")
    return "\n".join(lines)


def command(arg: str, store: Store, me: str, hours_spec: str = DEFAULT_HOURS, today: date | None = None) -> str:
    today = today or date.today()
    words = arg.split()
    schedule = store.load()
    if not words:
        return overview(schedule, today, hours_spec, store.where, me)
    removing = _fold(words[0]) in ("remover", "tirar", "apagar", "limpar")
    if removing:
        words = words[1:]
    if not words:
        return USAGE
    if _fold(words[0]) == "eu" and len(words) == 1:
        words = ["hoje", me]
    # dia(s) ou dia da semana
    weekly = _weekday(words[0]) if not _parse_day(words[0], today) else None
    first = _parse_day(words[0], today)
    last = first
    rest = words[1:]
    if first and len(words) >= 3 and _fold(words[1]) in ("a", "ate", "até", "-"):
        last = _parse_day(words[2], today)
        rest = words[3:]
        if last is None or last < first or (last - first).days > 62:
            return "⚠ Período inválido (até 62 dias, do primeiro para o último): `/plantao 24/12 a 31/12 joao`."
    if first is None and weekly is None:
        return USAGE
    if removing:
        if weekly is not None:
            schedule.weekly.pop(str(weekly), None)
            what = f"todo {WEEKDAY_NAMES[weekly]}"
        else:
            day = first
            while day <= last:
                schedule.days.pop(day.isoformat(), None)
                day += timedelta(days=1)
            what = f"{first:%d/%m}" + (f" a {last:%d/%m}" if last != first else "")
        result = _save(store, schedule, today)
        return result or f"🚨 Escala de {what} removida."
    if len(rest) != 1:
        return "Diga quem fica de plantão (um nome, como no `/quem`): `/plantao 24/12 ana`."
    who = _slug(rest[0]) if _fold(rest[0]) != "eu" else _slug(me)
    if not who:
        return USAGE
    if weekly is not None:
        schedule.weekly[str(weekly)] = who
        what = f"todo {WEEKDAY_NAMES[weekly]}"
    else:
        day = first
        while day <= last:
            schedule.days[day.isoformat()] = who
            day += timedelta(days=1)
        what = _label(first, today) + (f" até {_label(last, today)}" if last != first else "")
    problem = _save(store, schedule, today)
    if problem:
        return problem
    return (f"🚨 **{who}** de plantão {what}. Fora do horário de atendimento, os avisos da equipe vão só para o "
            "celular dessa pessoa (ela precisa ter o SupAux aberto e o `/celular` configurado).")


def _save(store: Store, schedule: Schedule, today: date) -> str:
    schedule.prune(today)
    try:
        store.save(schedule)
    except Exception as exc:  # noqa: BLE001 - pasta ou banco fora: mostra no chat
        return f"⚠ Não foi possível gravar a escala: {exc}"
    return ""
