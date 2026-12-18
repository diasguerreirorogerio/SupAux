"""Prazo de atendimento por cliente (`/prazo`) e o aviso quando o atendimento chega perto dele.

A meta geral continua em Configurações → Geral (`Meta por atendimento`). Um cliente pode ter um
prazo próprio, guardado como nota comum do cliente (a nota mais nova vale):

    /prazo Padaria Silva 30 min     anota "prazo: 30 min" nas notas do cliente
    /prazo Padaria Silva 1h30       (ou 2h, 90 min)
    /prazo Padaria Silva padrão     volta para a meta geral
    /prazo Padaria Silva            mostra o prazo desse cliente
    /prazo                          lista os clientes com prazo próprio

Escrever a nota à mão também vale: `/nota Padaria Silva | prazo: 45 min`.

Quando a conversa cita um cliente com prazo próprio, o cabeçalho, o `/encerrar` e o `/relatorio`
usam esse prazo; senão, a meta geral. O SupAux confere de minuto em minuto e avisa (chat, bandeja e
celular, junto com os monitores) quando o atendimento passa de 80% do prazo (Configurações → Geral)
e quando estoura. Cada aviso sai uma vez por atendimento.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from core import notes

DEFAULT_WARN_PERCENT = 80
MAX_MINUTES = 24 * 60
USAGE = ("Uso: `/prazo Padaria Silva 30 min` (ou `1h30`, `2h`) para um prazo próprio do cliente, "
         "`/prazo Padaria Silva padrão` para voltar à meta geral, `/prazo Padaria Silva` para ver "
         "e `/prazo` para listar.")

_DEFAULT_WORDS = ("padrão", "padrao", "geral", "remover", "nenhum", "sem prazo")
_DURATION = re.compile(
    r"^\s*(?:(?P<h>\d{1,2})\s*(?:h|hs|hora|horas)\s*(?P<hm>\d{1,2})?\s*(?:min|minutos?|m)?"
    r"|(?P<m>\d{1,4})\s*(?:min|minutos?|m)?)\s*$", re.IGNORECASE)
# "prazo: 30 min", "prazo de atendimento 1h30", "prazo 2h", "prazo: padrão"
_NOTE = re.compile(r"\bprazo\b(?:\s+de\s+atendimento)?\s*:?\s*(?P<what>[^\n|.;,]{1,20})", re.IGNORECASE)


def parse_duration(text: str) -> int | None:
    """Minutos de "30 min", "1h30", "2h", "90" (None se não for um tempo; 1 a 24 h)."""
    match = _DURATION.match(str(text or ""))
    if not match:
        return None
    if match.group("h") is not None:
        minutes = int(match.group("h")) * 60 + int(match.group("hm") or 0)
    else:
        minutes = int(match.group("m"))
    return minutes if 1 <= minutes <= MAX_MINUTES else None


def describe(minutes: int) -> str:
    hours, rest = divmod(int(minutes), 60)
    if not hours:
        return f"{rest} min"
    return f"{hours}h{rest:02d}" if rest else f"{hours}h"


def parse_note(text: str) -> int | None:
    """Prazo citado na nota: minutos, 0 para "padrão" (volta à meta geral) ou None se não fala de prazo."""
    found = None
    for match in _NOTE.finditer(str(text)):
        what = match.group("what").strip()
        if any(what.lower().startswith(w) for w in _DEFAULT_WORDS):
            found = 0
            continue
        words = what.split()
        for size in (3, 2, 1):  # "1h 30 min" / "30 min" / "2h"
            minutes = parse_duration(" ".join(words[:size])) if len(words) >= size else None
            if minutes is not None:
                found = minutes
                break
    return found


@dataclass
class Deadline:
    client: str
    minutes: int
    noted: str


def client_deadline(book: notes.NoteBook, name: str) -> Deadline | None:
    """O prazo próprio do cliente (a nota mais nova sobre prazo vale), ou None."""
    try:
        title, entries = book.load(name)
    except Exception:  # noqa: BLE001 - uma nota ilegível não pode derrubar o cabeçalho
        return None
    for when, text in reversed(entries):
        minutes = parse_note(text)
        if minutes is not None:
            return Deadline(title or name, minutes, when) if minutes else None
    return None


def all_deadlines(book: notes.NoteBook) -> list[Deadline]:
    found = []
    for name in book.names():
        deadline = client_deadline(book, name)
        if deadline:
            found.append(deadline)
    return sorted(found, key=lambda d: (d.minutes, d.client.lower()))


def goals_by_client(book: notes.NoteBook) -> dict[str, int]:
    """{cliente: minutos} para o /relatorio."""
    return {d.client: d.minutes for d in all_deadlines(book)}


def effective(said: str, book: notes.NoteBook, known: list[str], goal: int) -> tuple[int, str]:
    """(minutos, cliente) que valem para a conversa: o prazo do cliente citado, se ele tem um
    (só quando a conversa cita um cliente só), senão (meta geral, '')."""
    if said.strip() and known:
        clients = notes.find_clients(said, known, limit=2)
        if len(clients) == 1:
            deadline = client_deadline(book, clients[0])
            if deadline:
                return deadline.minutes, deadline.client
    return max(0, int(goal or 0)), ""


def label(minutes: int, client: str) -> str:
    """'prazo Padaria Silva 30 min' ou 'meta 20 min' (para o cabeçalho e o /encerrar)."""
    return f"prazo {client} {describe(minutes)}" if client else f"meta {describe(minutes)}"


def command(arg: str, book: notes.NoteBook, goal: int) -> str:
    arg = arg.strip()
    general = f"meta geral de {describe(goal)}" if goal else "sem meta geral (Configurações → Geral)"
    if not arg:
        found = all_deadlines(book)
        if not found:
            return (f"Nenhum cliente com prazo próprio; vale a {general}.\n\n" + USAGE
                    if goal else f"Nenhum cliente com prazo próprio e {general}.\n\n" + USAGE)
        lines = [f"**Prazo de atendimento por cliente** ({len(found)}; os outros seguem a {general})", "",
                 "| Cliente | Prazo | Anotado em |", "|---|---|---|"]
        lines += [f"| {d.client} | {describe(d.minutes)} | {d.noted} |" for d in found]
        return "\n".join(lines)
    words = arg.split()
    minutes = None
    name_words = words
    for size in (3, 2, 1):
        if len(words) > size:
            tail = " ".join(words[-size:])
            if tail.lower() in _DEFAULT_WORDS:
                minutes, name_words = 0, words[:-size]
                break
            parsed = parse_duration(tail)
            if parsed is not None:
                minutes, name_words = parsed, words[:-size]
                break
    name = " ".join(name_words).strip(" |")
    if minutes is None:
        if parse_duration(arg) is not None:
            return "Diga de qual cliente: `/prazo Padaria Silva 30 min`."
        known = book.names()
        match = notes.find_clients(name, known, limit=1) or [n for n in known if n.lower() == name.lower()]
        deadline = client_deadline(book, match[0]) if match else None
        if deadline:
            return (f"⏱ **{deadline.client}**: prazo de {describe(deadline.minutes)} por atendimento "
                    f"(anotado em {deadline.noted}). Para voltar à {general}: `/prazo {deadline.client} padrão`.")
        return f"**{name}** não tem prazo próprio; vale a {general}.\n\n" + USAGE
    if not name:
        return USAGE
    text = f"prazo: {describe(minutes)}" if minutes else "prazo: padrão"
    result = book.add(f"{name} | {text}")
    if result.startswith("⚠"):
        return result
    if minutes:
        return (f"⏱ Prazo de **{describe(minutes)}** anotado para **{name}**. Quando a conversa citar o cliente, "
                "o cabeçalho, o `/encerrar` e o `/relatorio` usam esse prazo, e o SupAux avisa quando estiver perto.")
    return f"⏱ **{name}** volta para a {general}."


class Warner:
    """Avisa uma vez por atendimento: perto do prazo (X%) e quando estoura."""

    def __init__(self) -> None:
        self._sent: dict[str, set[str]] = {}

    def done(self, conversation: str) -> None:
        """Atendimento encerrado: não avisa mais nada sobre ele."""
        self._sent[conversation] = {"near", "over"}

    def check(self, conversation: str, seconds: int, minutes: int, client: str,
              percent: int = DEFAULT_WARN_PERCENT) -> list[str]:
        if not conversation or minutes <= 0 or percent <= 0 or seconds <= 0:
            return []
        sent = self._sent.setdefault(conversation, set())
        if len(self._sent) > 50:  # conversas antigas não precisam ficar na memória
            for key in list(self._sent)[:-20]:
                if key != conversation:
                    self._sent.pop(key, None)
        who = f"de **{client}**" if client else "atual"
        limit = f"o prazo de {describe(minutes)}" if client else f"a meta de {describe(minutes)}"
        of_limit = f"do {limit[2:]}" if client else f"da {limit[2:]}"
        spent = max(1, round(seconds / 60))
        if seconds > minutes * 60:
            if "over" in sent:
                return []
            sent.update({"near", "over"})
            return [f"⚠ **O atendimento {who} passou {of_limit}** ({describe(spent)} até agora). "
                    "Se for demorar mais, combine o novo prazo com o cliente."]
        if seconds >= minutes * 60 * min(percent, 99) / 100 and "near" not in sent:
            sent.add("near")
            left = max(1, minutes - spent)
            return [f"⏱ **O atendimento {who} está perto {of_limit}**: {describe(spent)} até agora, "
                    f"faltam {describe(left)}."]
        return []
