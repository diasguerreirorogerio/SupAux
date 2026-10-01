"""Abrir chamado a partir do atendimento (`/chamado [título]`).

O rascunho (título, cliente, descrição = resumo do atendimento) é enviado por
POST JSON ao endereço configurado em Configurações → E-mail / Chamados (GLPI,
Jira, Zendesk, Power Automate, n8n… qualquer sistema que aceite um webhook),
SEMPRE depois de confirmação na tela. Token opcional em `TICKET_TOKEN` (.env).

Formato padrão do corpo:
    {"titulo": "...", "descricao": "...", "cliente": "...", "origem": "SupAux"}
Para outro formato, crie `data/chamado_modelo.json` usando {titulo}, {descricao},
{cliente} e {analista} como marcadores, ex.:
    {"fields": {"summary": "{titulo}", "description": "{descricao}"}}
Exemplos prontos (Jira, Power Automate/n8n) em `data/exemplos_chamado/`.

Autenticação (no .env): `TICKET_TOKEN=abc` envia `Authorization: Bearer abc`;
`TICKET_AUTH=Basic dXN1YXJpbzp0b2tlbg==` envia o cabeçalho exatamente assim
(Jira Cloud usa Basic com e-mail:token de API em base64).
"""
from __future__ import annotations

import getpass
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

TEMPLATE_FILE = Path("data/chamado_modelo.json")
TOKEN_ENV = "TICKET_TOKEN"
AUTH_ENV = "TICKET_AUTH"
TIMEOUT_S = 20
_ID_KEYS = ("id", "key", "number", "numero", "ticket", "ticket_id")


@dataclass
class TicketDraft:
    title: str
    description: str
    client: str
    url: str


def _analyst() -> str:
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001 - sem usuário no ambiente
        return ""


def build_payload(draft: TicketDraft, template: str | None = None) -> bytes:
    values = {"titulo": draft.title, "descricao": draft.description,
              "cliente": draft.client, "analista": _analyst()}
    if not template:
        body = {"titulo": draft.title, "descricao": draft.description,
                "cliente": draft.client, "origem": "SupAux"}
        return json.dumps(body, ensure_ascii=False).encode("utf-8")
    text = template
    for key, value in values.items():  # valor escapado para caber dentro de "..."
        text = text.replace("{" + key + "}", json.dumps(value, ensure_ascii=False)[1:-1])
    try:
        json.loads(text)
    except ValueError as exc:
        raise ValueError(f"o modelo {TEMPLATE_FILE} não é um JSON válido: {exc}") from exc
    return text.encode("utf-8")


def load_template(path: Path = TEMPLATE_FILE) -> str | None:
    try:
        return path.read_text(encoding="utf-8-sig")
    except OSError:
        return None


def _ticket_id(raw: bytes) -> str:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return ""
    if isinstance(data, list) and data:
        data = data[0]
    if not isinstance(data, dict):
        return ""
    for key in _ID_KEYS:
        if data.get(key) not in (None, ""):
            return str(data[key])
    return ""


def send(draft: TicketDraft, opener=None, template: str | None = None) -> tuple[bool, str]:
    """POST do chamado: (ok, mensagem para o chat)."""
    opener = opener or urllib.request.urlopen
    try:
        payload = build_payload(draft, template)
    except ValueError as exc:
        return False, str(exc)
    headers = {"Content-Type": "application/json; charset=utf-8", "User-Agent": "SupAux"}
    auth, token = os.environ.get(AUTH_ENV), os.environ.get(TOKEN_ENV)
    if auth:
        headers["Authorization"] = auth.strip()
    elif token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(draft.url, data=payload, headers=headers, method="POST")
    try:
        with opener(request, timeout=TIMEOUT_S) as response:
            ticket = _ticket_id(response.read(64 * 1024))
    except urllib.error.HTTPError as exc:
        hint = " (confira TICKET_TOKEN ou TICKET_AUTH no .env)" if exc.code in (401, 403) else ""
        return False, f"o sistema de chamados respondeu {exc.code} {exc.reason}{hint}"
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return False, f"não foi possível acessar o sistema de chamados: {getattr(exc, 'reason', exc)}"
    return True, (f"chamado **{ticket}** aberto" if ticket else "chamado enviado ao sistema")


def as_text(draft: TicketDraft) -> str:
    client = f"**Cliente:** {draft.client}\n\n" if draft.client else ""
    return f"**Título:** {draft.title}\n\n{client}**Descrição:**\n\n{draft.description}"
