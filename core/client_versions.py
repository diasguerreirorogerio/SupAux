"""Versão do sistema de cada cliente (`/versao`): quem está desatualizado em relação à versão de referência.

O sistema padrão é o NCA ADM (o nome fica em Configurações → Geral).

    /versao Padaria Silva 4.2.15     anota a versão do cliente (nota comum: "versão do NCA ADM: 4.2.15")
    /versao Padaria Silva            mostra a versão do cliente
    /versao referencia 4.3.0         a versão que todo mundo deveria ter (vale para a equipe)
    /versao                          todos os clientes, os desatualizados primeiro
    /versao desatualizados           só os desatualizados

Escrever a nota à mão também vale: `/nota Padaria Silva | versão: 4.2.15` (a nota mais nova vale).
A referência fica no banco do SupAux, na pasta da equipe (`versao_referencia.json`) ou em `data/`.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from core import notes

log = logging.getLogger(__name__)

DEFAULT_SYSTEM = "NCA ADM"
FILE_NAME = "versao_referencia.json"
LOCAL_FILE = Path("data") / FILE_NAME
STATE_KEY = "versao_referencia"
TEAM_ANALYST = ""
_VERSION = r"v?(\d+(?:\.\d+){1,3}[a-z]?)"


def usage(system: str) -> str:
    return (f"Uso: `/versao Padaria Silva 4.2.15` (versão do {system} do cliente), `/versao Padaria Silva`, "
            "`/versao referencia 4.3.0`, `/versao` (todos) e `/versao desatualizados`.")


def parse_version(text: str) -> str:
    match = re.fullmatch(_VERSION, str(text or "").strip(), re.IGNORECASE)
    return match.group(1).lower() if match else ""


def version_key(version: str) -> tuple:
    parts = re.findall(r"\d+|[a-z]", version.lower())
    return tuple(int(p) if p.isdigit() else ord(p) - 96 for p in parts)


def note_pattern(system: str) -> re.Pattern:
    """'versão do NCA ADM: 4.2.15', 'versão: 4.2.15', 'nca adm 4.2.15'."""
    name = r"\s+".join(re.escape(w) for w in system.split()) if system.strip() else "nca\\s+adm"
    return re.compile(rf"(?:\bvers[aã]o\b(?:\s+d[oa]\s+{name})?|\b{name}\b(?:\s+vers[aã]o)?)\s*:?\s*{_VERSION}(?![\d.])",
                      re.IGNORECASE)


def parse_note(text: str, system: str = DEFAULT_SYSTEM) -> str:
    found = ""
    for match in note_pattern(system).finditer(str(text)):
        found = match.group(1).lower()
    return found


@dataclass
class ClientVersion:
    client: str
    version: str
    noted: str


def client_version(book: notes.NoteBook, name: str, system: str = DEFAULT_SYSTEM) -> ClientVersion | None:
    try:
        title, entries = book.load(name)
    except Exception:  # noqa: BLE001 - nota ilegível
        return None
    for when, text in reversed(entries):
        version = parse_note(text, system)
        if version:
            return ClientVersion(title or name, version, when)
    return None


def all_versions(book: notes.NoteBook, system: str = DEFAULT_SYSTEM) -> list[ClientVersion]:
    found = [v for v in (client_version(book, n, system) for n in book.names()) if v]
    return sorted(found, key=lambda v: (version_key(v.version), v.client.lower()))


class Reference:
    """A versão de referência da equipe."""

    def __init__(self, db=None, team_dir: Path | None = None, local: Path = LOCAL_FILE) -> None:
        self.db = db
        self.path = Path(team_dir) / FILE_NAME if team_dir else local

    def load(self) -> dict:
        if self.db is not None:
            from core import appdb

            try:
                data = self.db.get_state(STATE_KEY, {}, analyst=TEAM_ANALYST)
            except appdb.AppDbError as exc:
                log.warning("Versão de referência: banco do SupAux fora (%s)", exc)
                data = {}
        else:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                data = {}
            except (OSError, ValueError) as exc:
                log.warning("Versão de referência ilegível (%s): %s", self.path, exc)
                data = {}
        return data if isinstance(data, dict) and parse_version(data.get("versao", "")) else {}

    def save(self, version: str, who: str, now: datetime) -> None:
        data = {"versao": version, "por": who, "quando": f"{now:%d/%m/%Y}"}
        if self.db is not None:
            self.db.set_state(STATE_KEY, data, analyst=TEAM_ANALYST)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def status(version: str, reference: str) -> tuple[str, str]:
    """(ícone, texto) da versão contra a referência."""
    if not reference:
        return "⚪", "sem referência"
    a, b = version_key(version), version_key(reference)
    if a < b:
        return "🔴", f"desatualizado (referência {reference})"
    if a > b:
        return "🟣", f"mais nova que a referência ({reference})"
    return "🟢", "em dia"


def client_line(book: notes.NoteBook, name: str, reference: str, system: str = DEFAULT_SYSTEM) -> str:
    found = client_version(book, name, system)
    if not found:
        return ""
    icon, text = status(found.version, reference)
    return f"{icon} **{system}:** versão {found.version}, {text}."


def command(arg: str, book: notes.NoteBook, reference: Reference, me: str, system: str = DEFAULT_SYSTEM,
            now: datetime | None = None) -> str:
    now = now or datetime.now()
    system = system.strip() or DEFAULT_SYSTEM
    words = arg.split()
    ref = reference.load()
    ref_version = ref.get("versao", "")
    first = notes._fold(words[0]) if words else ""
    if first in ("referencia", "ref", "atual"):
        if len(words) == 1:
            if not ref_version:
                return f"Sem versão de referência do {system}. Defina com `/versao referencia 4.3.0`."
            return f"Versão de referência do {system}: **{ref_version}** (definida por {ref.get('por', '?')} em {ref.get('quando', '?')})."
        version = parse_version(words[1])
        if not version:
            return f"⚠ `{words[1]}` não parece uma versão (ex.: 4.3.0)."
        try:
            reference.save(version, me, now)
        except Exception as exc:  # noqa: BLE001 - pasta ou banco fora
            return f"⚠ Não foi possível gravar a referência: {exc}"
        outdated = [v for v in all_versions(book, system) if version_key(v.version) < version_key(version)]
        return (f"🏷 Versão de referência do {system}: **{version}**. "
                + (f"{len(outdated)} cliente(s) desatualizado(s): `/versao desatualizados`." if outdated
                   else "Nenhum cliente anotado está abaixo dela."))
    if not words or first in ("desatualizados", "desatualizado", "atrasados"):
        only_old = bool(words)
        found = all_versions(book, system)
        if not found:
            return f"Nenhum cliente com a versão do {system} anotada.\n\n" + usage(system)
        shown = [v for v in found if not ref_version or not only_old
                 or version_key(v.version) < version_key(ref_version)]
        if only_old and not ref_version:
            return "Defina a versão de referência primeiro: `/versao referencia 4.3.0`."
        if not shown:
            return f"🟢 Todos os {len(found)} clientes anotados estão na referência ({ref_version}) ou acima."
        old = sum(1 for v in found if ref_version and version_key(v.version) < version_key(ref_version))
        head = f"🏷 **Versão do {system} por cliente** ({len(found)}"
        head += f"; {old} desatualizado(s), referência {ref_version})" if ref_version else "; sem referência definida)"
        lines = [head, "", "| Cliente | Versão | Situação | Anotado em |", "|---|---|---|---|"]
        for v in shown:
            icon, text = status(v.version, ref_version)
            lines.append(f"| {v.client.replace('|', '/')} | {v.version} | {icon} {text} | {v.noted} |")
        if not ref_version:
            lines += ["", "Defina a versão que todos deveriam ter com `/versao referencia 4.3.0`."]
        return "\n".join(lines)
    version = parse_version(words[-1]) if len(words) > 1 else ""
    name = " ".join(words[:-1] if version else words).strip(" |")
    known = book.names()
    match = [n for n in known if notes._fold(n) == notes._fold(name)] or notes.find_clients(name, known, limit=1)
    if not version:
        found = client_version(book, match[0], system) if match else None
        if not found:
            return f"**{name}** não tem a versão do {system} anotada.\n\n" + usage(system)
        icon, text = status(found.version, ref_version)
        return f"{icon} **{found.client}**: {system} {found.version}, {text} (anotado em {found.noted})."
    client = match[0] if match else name
    result = book.add(f"{client} | versão do {system}: {version}")
    if result.startswith("⚠"):
        return result
    icon, text = status(version, ref_version)
    return f"🏷 **{client}**: {system} {version} anotado ({icon} {text})"
