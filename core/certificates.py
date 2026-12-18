"""Vencimento do certificado digital de cada cliente (`/certificados`) e os avisos antes de vencer.

A validade é uma nota comum do cliente, como no `/acessar`:

    /nota Padaria Silva | certificado: vence 15/03/2027
    /nota Padaria Silva | certificado A1 vence em 15/03/2028     (renovou: a nota mais nova vale)

    /certificados        clientes com certificado anotado, do que vence primeiro ao último
    /certificados 60     só os que vencem nos próximos 60 dias (e os vencidos)

O SupAux confere uma vez por dia e avisa no chat, na bandeja e no celular (`/celular`, junto
com os monitores) quando faltam 30 e 7 dias (Configurações → Fiscal) e no dia em que vence.
Cada aviso sai uma vez por certificado: quem já foi avisado fica em
`data/certificados_avisados.json` (neste computador).
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from core.export import slugify

log = logging.getLogger(__name__)

ALERTED_FILE = Path("data/certificados_avisados.json")
DEFAULT_DAYS = "30,7"
USAGE = ("Anote a validade numa nota do cliente: `/nota Padaria Silva | certificado: vence 15/03/2027`. "
         "Renovou? Uma nota nova com a data nova vale no lugar da antiga.")

# "certificado ... vence/validade/válido até/expira ... 15/03/2027" ou "certificado: 15/03/2027"
_NOTE = re.compile(
    r"\bcert(?:ificado)?\b\.?(?P<mid>[^\n|]{0,60}?)(?P<d>\d{1,2})/(?P<m>\d{1,2})/(?P<y>\d{4}|\d{2})\b",
    re.IGNORECASE)
_KEYWORD = re.compile(r"venc|validade|v[aá]lid|expira|até|ate\b", re.IGNORECASE)
_ONLY_LABEL = re.compile(r"^[\s\w\-]{0,25}:\s*$")  # "certificado:", "certificado A1:", "cert e-CNPJ:"


@dataclass
class Certificate:
    client: str
    expires: date
    noted: str  # quando a nota foi escrita (como o /cliente mostra)

    def days_left(self, today: date) -> int:
        return (self.expires - today).days


def parse_note(text: str) -> date | None:
    """Data de validade citada na nota, ou None (ex.: "trocou o certificado em 01/10" não conta)."""
    found = None
    for match in _NOTE.finditer(str(text)):
        mid = match.group("mid")
        if not (_KEYWORD.search(mid) or _ONLY_LABEL.match(mid)):
            continue
        year = int(match.group("y"))
        year += 2000 if year < 100 else 0
        try:
            found = date(year, int(match.group("m")), int(match.group("d")))
        except ValueError:
            continue
    return found


def from_notes(book) -> list[Certificate]:
    """Um certificado por cliente: o da nota mais recente que cita a validade."""
    out = []
    for key in book.keys():
        title, entries = book.load(key)
        for when, text in reversed(entries):  # mais recentes primeiro
            expires = parse_note(text)
            if expires is not None:
                out.append(Certificate(title, expires, when))
                break
    return sorted(out, key=lambda c: (c.expires, c.client.lower()))


def thresholds(spec: str) -> list[int]:
    """"30,7" -> [30, 7] (maiores primeiro). Vazio = sem avisos antes; o do dia sempre vale."""
    days = {int(d) for d in re.findall(r"\d+", str(spec or "")) if 0 < int(d) <= 365}
    return sorted(days, reverse=True)


def _when(days: int) -> str:
    if days < 0:
        return f"venceu há {-days} dia(s)"
    if days == 0:
        return "vence hoje"
    if days == 1:
        return "vence amanhã"
    return f"vence em {days} dias"


def report(certs: list[Certificate], arg: str = "", today: date | None = None, alert_days: str = DEFAULT_DAYS) -> str:
    today = today or date.today()
    limit = None
    digits = re.sub(r"\D", "", arg)
    if digits:
        limit = int(digits)
    elif arg.strip():
        return "Uso: `/certificados [dias]` (ex.: `/certificados 60`)."
    if not certs:
        return "Nenhum cliente com a validade do certificado anotada. " + USAGE
    shown = [c for c in certs if limit is None or c.days_left(today) <= limit]
    if not shown:
        return f"Nenhum certificado vence nos próximos {limit} dias ({len(certs)} anotado(s))."
    first = max(thresholds(alert_days) or [0])
    lines = ["| Cliente | Validade | Situação | Anotado em |", "|---|---|---|---|"]
    for c in shown:
        days = c.days_left(today)
        icon = "🔴" if days <= 7 else "🟡" if days <= max(first, 7) else "🟢"
        lines.append(f"| {c.client.replace('|', '/')} | {c.expires:%d/%m/%Y} | {icon} {_when(days)} | {c.noted} |")
    soon = sum(1 for c in shown if 0 <= c.days_left(today) <= max(first, 7))
    expired = sum(1 for c in shown if c.days_left(today) < 0)
    head = f"📜 **Certificados digitais** ({len(shown)})"
    extra = []
    if expired:
        extra.append(f"{expired} vencido(s)")
    if soon:
        extra.append(f"{soon} vencendo em até {max(first, 7)} dias")
    if extra:
        head += ": " + ", ".join(extra)
    days_text = ", ".join(str(d) for d in thresholds(alert_days))
    tail = (f"Aviso no chat e no celular {'com ' + days_text + ' dias de antecedência e ' if days_text else ''}"
            "no dia do vencimento. Renovou? `/nota <cliente> | certificado: vence <nova data>`.")
    return "\n".join([head, "", *lines, "", tail])


def client_line(book, name: str, today: date | None = None) -> str:
    """Linha do `/cliente` com a validade do certificado ("" quando não há nota)."""
    title, entries = book.load(name)
    for _, text in reversed(entries):
        expires = parse_note(text)
        if expires is not None:
            days = (expires - (today or date.today())).days
            icon = "🔴" if days <= 7 else "🟡" if days <= 30 else "📜"
            return f"{icon} **Certificado digital:** {_when(days)} ({expires:%d/%m/%Y})."
    return ""


# ---------------------------------- avisos ---------------------------------- #
class AlertLog:
    """Quais avisos já saíram (cliente + validade + marco), para não repetir."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or ALERTED_FILE

    def load(self) -> set[str]:
        try:
            return set(json.loads(self.path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return set()
        except (OSError, ValueError, TypeError) as exc:
            log.warning("Arquivo de avisos de certificado ilegível (%s): %s", self.path, exc)
            return set()

    def save(self, keys: set[str]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(sorted(keys), ensure_ascii=False, indent=0), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as exc:
            log.warning("Não foi possível gravar os avisos de certificado: %s", exc)


def due_alerts(certs: list[Certificate], sent: set[str], today: date, alert_days: str) -> list[str]:
    """Avisos a mostrar agora; acrescenta em `sent` o que avisou.

    Só o marco mais próximo sai (quem abre o app faltando 5 dias recebe o de 7, não o de 30
    também); certificado vencido há mais de 30 dias não avisa mais."""
    marks = thresholds(alert_days) + [0]
    out = []
    for c in certs:
        days = c.days_left(today)
        if days < -30:
            continue
        crossed = [m for m in marks if days <= m]
        if not crossed:
            continue
        mark = min(crossed)
        base = f"{slugify(c.client)}|{c.expires.isoformat()}|"
        if base + str(mark) in sent:
            continue
        sent.update(base + str(m) for m in crossed)  # os marcos maiores também ficam para trás
        when = _when(days)
        icon = "🔴" if days <= 7 else "🟡"
        out.append(f"{icon} **Certificado digital de {c.client} {when}** ({c.expires:%d/%m/%Y}). "
                   f"Combine a renovação com o cliente; veja todos com `/certificados`.")
    return out


class Watch:
    def __init__(self, path: Path | None = None) -> None:
        self.log = AlertLog(path)
        self.last_day: date | None = None

    def run_due(self, book, settings, now: datetime | None = None) -> list[str]:
        """Confere uma vez por dia (o primeiro ciclo depois de abrir o app também)."""
        today = (now or datetime.now()).date()
        if self.last_day == today:
            return []
        self.last_day = today
        try:
            certs = from_notes(book)
            if not certs:
                return []
            sent = self.log.load()
            before = set(sent)
            alerts = due_alerts(certs, sent, today, getattr(settings, "cert_alert_days", DEFAULT_DAYS))
            if sent != before:
                self.log.save(sent)
            return alerts
        except Exception:  # noqa: BLE001 - nunca derruba o ciclo dos monitores
            log.exception("Falha ao conferir os certificados")
            return []
