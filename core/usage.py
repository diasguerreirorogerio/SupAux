"""Contagem de tokens consumidos na OpenAI (sessão atual e acumulado por mês).

O acumulado mensal fica em `data/usage.json` para o usuário acompanhar o gasto
e perceber a tempo quando o crédito pode acabar. Conta apenas as chamadas de
chat (os embeddings da base são pequenos e ficam em cache).
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

USAGE_FILE = Path("data/usage.json")


@dataclass
class Totals:
    input_tokens: int = 0
    output_tokens: int = 0
    requests: int = 0

    def add(self, input_tokens: int, output_tokens: int, requests: int = 1) -> None:
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.requests += requests

    def describe(self) -> str:
        return (f"{self.input_tokens:,} de entrada + {self.output_tokens:,} de saída "
                f"em {self.requests} chamada(s)").replace(",", ".")


class UsageTracker:
    def __init__(self, path: Path = USAGE_FILE) -> None:
        self.path = path
        self.session = Totals()

    def record(self, messages) -> Totals:
        """Soma o `usage_metadata` dos AIMessages de um turno. Retorna o total do turno."""
        turn = Totals()
        for msg in messages:
            usage = getattr(msg, "usage_metadata", None)
            if usage:
                turn.add(int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0)))
        if turn.requests:
            self.session.add(turn.input_tokens, turn.output_tokens, turn.requests)
            self._persist(turn)
        return turn

    def month(self, key: str | None = None) -> Totals:
        data = self._load().get(key or _month_key(), {})
        return Totals(data.get("input_tokens", 0), data.get("output_tokens", 0),
                      data.get("requests", 0))

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _persist(self, turn: Totals) -> None:
        data = self._load()
        month = data.setdefault(_month_key(), {})
        for field in ("input_tokens", "output_tokens", "requests"):
            month[field] = month.get(field, 0) + getattr(turn, field)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as exc:  # contagem é informativa: nunca atrapalha a resposta
            log.warning("Não foi possível salvar o uso de tokens: %s", exc)


def _month_key() -> str:
    return datetime.now().strftime("%Y-%m")
