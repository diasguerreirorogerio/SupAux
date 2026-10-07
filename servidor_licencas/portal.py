"""Painel do cliente: sessão assinada e limite de tentativas.

Entrada: chave da licença + e-mail cadastrado na compra (os dois). A sessão é um token
`base64(json).hmac` de 2 horas, assinado com um segredo derivado da chave privada do servidor
(nunca sai daqui). Sem e-mail cadastrado a licença não entra no painel.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta

SESSION_HOURS = 2
MAX_FAILURES = 5
LOCK_MINUTES = 15


class Sessions:
    def __init__(self, private_key: str):
        self._secret = hashlib.sha256(b"supaux-portal:" + private_key.encode()).digest()

    def issue(self, key: str, now: datetime) -> str:
        body = base64.urlsafe_b64encode(json.dumps(
            {"k": key, "exp": (now + timedelta(hours=SESSION_HOURS)).timestamp()}).encode()).decode()
        return f"{body}.{self._sign(body)}"

    def read(self, token: str, now: datetime) -> str | None:
        """A chave da sessão, ou None se o token for falso, adulterado ou vencido."""
        body, _, signature = token.partition(".")
        if not body or not hmac.compare_digest(self._sign(body), signature):
            return None
        try:
            data = json.loads(base64.urlsafe_b64decode(body.encode()))
            if float(data["exp"]) < now.timestamp():
                return None
            return str(data["k"])
        except (ValueError, KeyError, TypeError):
            return None

    def _sign(self, body: str) -> str:
        return hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()


MAX_TRACKED = 1000  # acima disso, os registros vencidos são descartados (a memória não cresce sem fim)


def prune_recent(table: dict[str, list[datetime]], now: datetime, window: timedelta) -> None:
    """Remove de `table` os endereços sem nenhum registro dentro da janela."""
    if len(table) <= MAX_TRACKED:
        return
    for key in [k for k, times in table.items() if not any(now - t < window for t in times)]:
        del table[key]


class Limiter:
    """Bloqueia por 15 minutos depois de 5 tentativas erradas (por chave e endereço)."""

    def __init__(self):
        self._failures: dict[str, list[datetime]] = {}

    def blocked(self, who: str, now: datetime) -> bool:
        recent = [t for t in self._failures.get(who, []) if now - t < timedelta(minutes=LOCK_MINUTES)]
        self._failures[who] = recent
        return len(recent) >= MAX_FAILURES

    def fail(self, who: str, now: datetime) -> None:
        prune_recent(self._failures, now, timedelta(minutes=LOCK_MINUTES))
        self._failures.setdefault(who, []).append(now)

    def reset(self, who: str) -> None:
        self._failures.pop(who, None)


def same_email(a: str, b: str) -> bool:
    a, b = a.strip().lower(), b.strip().lower()
    return bool(a) and bool(b) and secrets.compare_digest(a.encode(), b.encode())
