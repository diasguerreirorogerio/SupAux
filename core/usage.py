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

from core import appdb, storage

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
    def __init__(self, path: Path = USAGE_FILE, db=None) -> None:
        self.path = path
        self._db_fixed = db
        self._use_default_db = path == USAGE_FILE
        self.session = Totals()

    @property
    def db(self):
        if self._db_fixed is not None:
            return self._db_fixed
        return appdb.current() if self._use_default_db else None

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
        db = self.db
        if db is not None:
            try:
                row = db.one("SELECT entrada, saida, chamadas FROM uso_ia WHERE analista = %s AND mes = %s",
                             (db.analyst, key or _month_key()))
                return Totals(int(row["entrada"]), int(row["saida"]), int(row["chamadas"])) if row else Totals()
            except appdb.AppDbError as exc:
                log.warning("Uso da IA do banco indisponível: %s", exc)
        data = self._load().get(key or _month_key(), {})
        return Totals(data.get("input_tokens", 0), data.get("output_tokens", 0),
                      data.get("requests", 0))

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _persist(self, turn: Totals) -> None:
        db = self.db
        if db is not None:
            try:
                db.execute("INSERT INTO uso_ia (analista, mes, entrada, saida, chamadas) VALUES (%s, %s, %s, %s, %s) "
                           "ON CONFLICT (analista, mes) DO UPDATE SET entrada = uso_ia.entrada + excluded.entrada, "
                           "saida = uso_ia.saida + excluded.saida, chamadas = uso_ia.chamadas + excluded.chamadas",
                           (db.analyst, _month_key(), turn.input_tokens, turn.output_tokens, turn.requests))
                return
            except appdb.AppDbError as exc:
                log.warning("Uso da IA gravado em arquivo (banco indisponível): %s", exc)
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


@storage.importer("uso da IA")
def import_file(db, data_dir: Path) -> int:
    path = data_dir / USAGE_FILE.name
    if not storage.begin(db, path):
        return 0
    data = UsageTracker(path)._load()
    count = 0
    with db.transaction() as tx:
        for month, values in data.items():
            if not isinstance(values, dict):
                continue
            tx.execute("INSERT INTO uso_ia (analista, mes, entrada, saida, chamadas) VALUES (%s, %s, %s, %s, %s) "
                       "ON CONFLICT (analista, mes) DO UPDATE SET entrada = uso_ia.entrada + excluded.entrada, "
                       "saida = uso_ia.saida + excluded.saida, chamadas = uso_ia.chamadas + excluded.chamadas",
                       (db.analyst, month, int(values.get("input_tokens", 0)),
                        int(values.get("output_tokens", 0)), int(values.get("requests", 0))))
            count += 1
    storage.finish(db, path)
    return count
