"""Loja caiu no RGConnect: o aviso de máquina ou rede offline vira um atendimento com o cliente certo.

O RGConnect avisa no Telegram (e no WhatsApp) quando uma máquina ou a rede inteira de uma loja fica
offline. Há dois jeitos de trazer esse aviso para o SupAux:

- **Colar no chat** (ou `/loja-caiu <aviso>`): a conversa atual vira o atendimento dessa loja.
- **Encaminhar para o bot do SupAux no Telegram** (Configurações → Celular → "Abrir atendimento com
  avisos do RGConnect"): só das conversas autorizadas. O SupAux abre um atendimento novo no
  histórico e avisa no chat, sem mexer na conversa que estiver aberta. Nenhum comando roda pelo
  Telegram: o bot só reconhece o texto do aviso.

O cliente sai das notas: `rede rgconnect: Padaria Centro` (o nome da rede no RGConnect), as máquinas
de `rgconnect: caixa01` (as do `/acessar`) ou o nome do cliente dentro do nome da rede.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

USAGE = ("Uso: `/loja-caiu <aviso do RGConnect>` (cole o aviso de máquina ou rede offline). Colar o aviso "
         "direto no chat também funciona.")
_NETWORK_NOTE = re.compile(r"\brede\s+(?:do\s+|no\s+)?rg\s*connect\b\s*[:=]?\s*([^\n|;]+)", re.IGNORECASE)
_WHOLE = re.compile(r"A rede (?P<net>.+?) está inteira offline: as (?P<n>\d+) máquinas estão sem conexão há "
                    r"(?P<min>\d+) min(?: \((?P<names>[^)]*)\))?", re.IGNORECASE)
_MANY = re.compile(r"(?P<n>\d+) máquinas da rede (?P<net>.+?) estão offline há (?P<min>\d+) min(?::\s*(?P<names>.+))?",
                   re.IGNORECASE)
_ONE = re.compile(r"(?P<name>[^\s()]+) \((?P<net>[^)]+)\) está offline há (?P<min>\d+) min", re.IGNORECASE)


@dataclass
class Alert:
    network: str
    machines: list[str] = field(default_factory=list)
    minutes: int = 0
    whole: bool = False
    total: int = 0
    more: int = 0  # "e mais 3"

    def describe(self) -> str:
        if self.whole:
            names = f" ({', '.join(self.machines)}{f' e mais {self.more}' if self.more else ''})" if self.machines else ""
            return (f"rede **{self.network}** inteira offline: {self.total} máquina(s) sem conexão há "
                    f"{self.minutes} min{names}")
        if len(self.machines) == 1 and not self.more:
            return f"**{self.machines[0]}** (rede {self.network}) offline há {self.minutes} min"
        names = ", ".join(self.machines) + (f" e mais {self.more}" if self.more else "")
        count = len(self.machines) + self.more
        return f"{count} máquina(s) da rede **{self.network}** offline há {self.minutes} min: {names}"


def _clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", str(text or ""))  # o aviso do RGConnect vem em HTML no Telegram
    text = text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&").replace("**", "")
    return " ".join(text.split())


def _names(raw: str | None) -> tuple[list[str], int]:
    raw = (raw or "").strip().rstrip(".")
    if not raw:
        return [], 0
    more = 0
    found = re.search(r"\s+e mais (\d+)$", raw)
    if found:
        more, raw = int(found.group(1)), raw[:found.start()]
    parts = re.split(r",\s*|\s+e\s+", raw)
    return [p.strip() for p in parts if p.strip()], more


def parse(text: str) -> Alert | None:
    """O aviso de offline do RGConnect (máquina, várias máquinas ou a rede inteira), ou None."""
    plain = _clean(text)
    match = _WHOLE.search(plain)
    if match:
        names, more = _names(match.group("names"))
        return Alert(match.group("net").strip(), names, int(match.group("min")), True, int(match.group("n")), more)
    match = _MANY.search(plain)
    if match:
        names, more = _names(re.split(r"\.\s", match.group("names") or "")[0])
        return Alert(match.group("net").strip(), names, int(match.group("min")), False, int(match.group("n")), more)
    match = _ONE.search(plain)
    if match:
        name = match.group("name").strip()
        return Alert(match.group("net").strip(), [name], int(match.group("min")), False, 1)
    return None


def looks_like_alert(text: str) -> bool:
    """Para o chat: a mensagem inteira é um aviso do RGConnect (e não uma pergunta que cita um)?"""
    plain = _clean(text)
    return bool(plain) and len(plain) < 800 and parse(plain) is not None and \
        bool(re.match(r"^\W*(?:A rede|\d+ máquinas da rede|[^\s()]+ \([^)]+\) está offline)", plain))


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text).lower())
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


def _host(name: str) -> str:
    return _fold(name).split(".")[0]


def find_client(alert: Alert, book, domain: str = "") -> tuple[str, str]:
    """(cliente, por quê) a partir das notas; ('', '') se nenhum cliente bate."""
    from core import notes, remote_access

    network = _fold(alert.network)
    machines = {_host(m) for m in alert.machines}
    by_machine = ""
    for key in book.keys():
        title, entries = book.load(key)
        texts = [t for _, t in entries]
        for text in reversed(texts):
            for match in _NETWORK_NOTE.finditer(text):
                if _fold(match.group(1)).strip(" .") == network:
                    return title, f"nota `rede rgconnect: {alert.network}`"
        if machines and not by_machine:
            noted = {_host(h) for h in remote_access.machines_in(texts, domain)}
            if machines & noted:
                by_machine = title
    if by_machine:
        return by_machine, "máquina cadastrada com `rgconnect:`"
    found = notes.find_clients(alert.network, book.names(), limit=1)
    if found:
        return found[0], "nome do cliente no nome da rede"
    return "", ""


def opening_text(alert: Alert, client: str, how: str) -> str:
    """Primeira mensagem do atendimento (no histórico, como se o analista tivesse escrito)."""
    who = client or alert.network
    return f"🔴 Loja fora do ar no RGConnect: {who}. {_plain(alert.describe())}." + (f" (cliente pela {how})" if how else "")


def _plain(text: str) -> str:
    return text.replace("**", "")


def reply(alert: Alert, client: str, how: str, notes_text: str = "", via_telegram: bool = False) -> str:
    """O que o SupAux responde no atendimento aberto."""
    lines = [f"🔴 **Loja fora do ar: {client or alert.network}**", "", f"O RGConnect avisou: {alert.describe()}."]
    if client:
        lines.append(f"Cliente identificado pela {how}.")
    else:
        lines.append(f"Não achei o cliente da rede **{alert.network}** nas notas. Anote com "
                     f"`/nota <cliente> | rede rgconnect: {alert.network}` para da próxima vez abrir já com o cliente.")
    lines += ["", "**Próximos passos:**"]
    if alert.whole:
        lines.append("- Todas as máquinas caíram juntas: o mais provável é internet ou energia da loja. Ligue para o "
                     "cliente e peça para conferir o roteador e o modem.")
    else:
        lines.append("- Só parte das máquinas caiu: confira se o computador está ligado, com rede, e se o RGConnect "
                     "está aberto nele.")
    if client:
        lines.append(f"- `/acessar {client}` confere se a máquina já voltou e abre a Área de Trabalho Remota.")
        lines.append(f"- `/cliente {client}` mostra as notas e os atendimentos anteriores.")
    if notes_text:
        lines += ["", notes_text]
    if via_telegram:
        lines += ["", "*Aberto a partir do aviso encaminhado ao bot no Telegram.*"]
    return "\n".join(lines)


def last_notes(book, client: str, limit: int = 3) -> str:
    try:
        _, entries = book.load(client)
    except Exception:  # noqa: BLE001 - notas fora do ar: segue sem elas
        return ""
    if not entries:
        return ""
    recent = entries[-limit:]
    return "**Últimas notas:**\n" + "\n".join(f"- {when}: {text}" for when, text in reversed(recent))
