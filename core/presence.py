"""Quem da equipe está no SupAux agora (`/quem`) e ausências (`/ausente`, `/voltei`).

Só com o banco do SupAux: cada SupAux aberto marca "visto agora" de minuto em minuto (tabela `estado`,
chave `presenca`), e a ausência fica na chave `ausencia` com o motivo e, se informado, até quando.
Uma ausência com hora marcada acaba sozinha. Nada do que a pessoa faz é registrado aqui: só se o
SupAux dela está aberto.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta

from core import appdb

log = logging.getLogger(__name__)

ONLINE_FOR = timedelta(minutes=3)  # sem sinal há mais tempo que isso = SupAux fechado
_UNTIL = re.compile(r"(?:^|\s+)(?:at[eé]\s+)?(\d{1,2}:\d{2}|\d+\s*(?:h|m|min)(?:\s*\d+\s*(?:m|min)?)?)\s*$",
                    re.IGNORECASE)
NO_DB = ("Isto usa o banco do SupAux (Configurações → Banco do SupAux): é por ele que cada SupAux "
         "aberto avisa os colegas que está online.")


def touch(db, now: datetime | None = None) -> None:
    """'Estou aqui' (chamado de minuto em minuto pelo worker)."""
    db.set_state("presenca", {"visto": (now or datetime.now()).isoformat(timespec="seconds"),
                              "maquina": db.machine})


def _away_active(away, now: datetime) -> dict | None:
    if not isinstance(away, dict):
        return None
    until = away.get("ate") or ""
    if until:
        try:
            if datetime.fromisoformat(until) <= now:
                return None  # passou da hora marcada: voltou sozinho
        except ValueError:
            return None
    return away


def team_status(db, now: datetime | None = None) -> dict[str, dict]:
    """{analista: {"visto": datetime|None, "ausencia": dict|None}} de quem já usou o SupAux com este banco."""
    now = now or datetime.now()
    out: dict[str, dict] = {}
    for row in db.query("SELECT analista, chave, valor FROM estado WHERE chave IN ('presenca', 'ausencia')"):
        entry = out.setdefault(row["analista"], {"visto": None, "ausencia": None})
        value = row["valor"]
        if row["chave"] == "presenca" and isinstance(value, dict):
            try:
                entry["visto"] = datetime.fromisoformat(value.get("visto", ""))
            except ValueError:
                pass
        elif row["chave"] == "ausencia":
            entry["ausencia"] = _away_active(value, now)
    return out


def _ago(moment: datetime, now: datetime) -> str:
    minutes = int((now - moment).total_seconds() // 60)
    if minutes < 60:
        return f"há {max(minutes, 1)} min"
    if moment.date() == now.date():
        return f"hoje às {moment:%H:%M}"
    if moment.date() == (now - timedelta(days=1)).date():
        return f"ontem às {moment:%H:%M}"
    return f"em {moment:%d/%m às %H:%M}"


def label(entry: dict, now: datetime) -> str:
    seen, away = entry.get("visto"), entry.get("ausencia")
    online = seen is not None and now - seen <= ONLINE_FOR
    if away:
        until = away.get("ate") or ""
        when = f" até {datetime.fromisoformat(until):%H:%M}" if until else ""
        reason = f": {away.get('motivo')}" if away.get("motivo") else ""
        return f"🌙 ausente{reason}{when}" + ("" if online else " (SupAux fechado)")
    if online:
        return "🟢 online"
    return f"⚪ visto {_ago(seen, now)}" if seen else "⚪ nunca visto"


def who_command(db, me: str, now: datetime | None = None) -> str:
    """`/quem`: a equipe, os online primeiro."""
    if db is None:
        return NO_DB
    now = now or datetime.now()
    try:
        status = team_status(db, now)
    except appdb.AppDbError as exc:
        return f"⚠ Não foi possível ver a equipe: {exc}."
    others = {k: v for k, v in status.items() if k != me}
    if not others:
        return "Ainda não vi nenhum colega usando o SupAux com este banco."

    def order(item):  # disponíveis, depois ausentes, depois os que não estão; mais recentes primeiro
        name, entry = item
        state, seen = label(entry, now), entry.get("visto")
        rank = 0 if state.startswith("🟢") else 1 if state.startswith("🌙") else 2
        return (rank, -seen.timestamp() if seen else float("inf"), name)

    lines = ["**Equipe no SupAux**", "", "| Analista | Situação |", "|---|---|"]
    lines += [f"| {name} | {label(entry, now)} |" for name, entry in sorted(others.items(), key=order)]
    online = sum(1 for e in others.values() if label(e, now).startswith("🟢"))
    lines += ["", f"{online} colega(s) disponível(is) agora. Passe um atendimento com `/passar <analista>`."]
    return "\n".join(lines)


def away_command(db, arg: str, now: datetime | None = None) -> str:
    """`/ausente [motivo] [até 13:30 | 1h]`."""
    if db is None:
        return NO_DB
    from core.reminders import parse_when

    now = now or datetime.now()
    text, until = arg.strip(), None
    found = _UNTIL.search(text)
    if found:
        try:
            until = parse_when(found.group(1).replace(" ", ""), now)
            text = text[:found.start()].strip()
        except ValueError:
            until = None
    db.set_state("ausencia", {"motivo": text[:80], "ate": until.isoformat(timespec="minutes") if until else "",
                              "desde": now.isoformat(timespec="minutes")})
    when = f" até **{until:%H:%M}**" if until else ""
    back = "volta sozinho no horário" if until else "use `/voltei` quando voltar"
    return (f"🌙 Você está **ausente**{(': ' + text) if text else ''}{when}. Os colegas veem no `/quem`, e o "
            f"`/passar` avisa quem tentar passar um atendimento para você ({back}).")


def back_command(db) -> str:
    if db is None:
        return NO_DB
    db.set_state("ausencia", None)
    return "🟢 Bem-vindo de volta: você aparece como **disponível** no `/quem`."


def handoff_warning(db, colleague: str, now: datetime | None = None) -> str:
    """Aviso para o `/passar` e o `/lembrar-para` ('' se o colega está disponível ou sem informação)."""
    if db is None:
        return ""
    now = now or datetime.now()
    try:
        entry = team_status(db, now).get(colleague)
    except appdb.AppDbError:
        return ""
    if not entry:
        return ""
    state = label(entry, now)
    if state.startswith("🟢"):
        return ""
    if state.startswith("🌙"):
        return f"\n\n*⚠ {colleague} está {state[2:]}: vai ver quando voltar.*"
    return f"\n\n*⚠ {colleague} não está com o SupAux aberto ({state[2:]}): vai ver quando abrir.*"
