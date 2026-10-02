"""Banco do servidor de licenças (SQLite): licenças vendidas e ativações por analista."""
from __future__ import annotations

import secrets
import sqlite3
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sem 0/O/1/I: a chave é ditada e digitada
SEAT_WINDOW_DAYS = 30

SCHEMA = """
CREATE TABLE IF NOT EXISTS licencas (
    chave TEXT PRIMARY KEY, cliente TEXT NOT NULL, email TEXT NOT NULL DEFAULT '',
    plano TEXT NOT NULL, vagas INTEGER NOT NULL, validade TEXT NOT NULL,
    situacao TEXT NOT NULL DEFAULT 'ativa', criada TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ativacoes (
    chave TEXT NOT NULL, analista TEXT NOT NULL, computador TEXT NOT NULL,
    versao TEXT NOT NULL DEFAULT '', primeira TEXT NOT NULL, ultima TEXT NOT NULL,
    PRIMARY KEY (chave, analista, computador)
);
"""


def new_key() -> str:
    return "SUPX-" + "-".join("".join(secrets.choice(ALPHABET) for _ in range(4))
                              for _ in range(3))


def normalize_key(text: str) -> str:
    return text.strip().upper()


class Store:
    def __init__(self, path: str | Path):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.executescript(SCHEMA)

    def _run(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
            self._db.commit()
        return rows

    def create(self, cliente: str, plano: str, vagas: int, validade: date, email: str = "",
               now: datetime | None = None) -> dict:
        key = new_key()
        self._run("INSERT INTO licencas VALUES (?,?,?,?,?,?,?,?)",
                  (key, cliente, email, plano, vagas, validade.isoformat(), "ativa",
                   (now or datetime.now()).isoformat(timespec="seconds")))
        return self.get(key)  # type: ignore[return-value]

    def get(self, key: str) -> dict | None:
        rows = self._run("SELECT * FROM licencas WHERE chave = ?", (normalize_key(key),))
        return dict(rows[0]) if rows else None

    def list(self) -> list[dict]:
        return [dict(r) for r in self._run("SELECT * FROM licencas ORDER BY criada, chave")]

    def update(self, key: str, **fields) -> dict | None:
        allowed = {"validade", "situacao", "vagas"}
        if not fields or set(fields) - allowed:
            raise ValueError("campo não permitido")
        sets = ", ".join(f"{name} = ?" for name in fields)
        self._run(f"UPDATE licencas SET {sets} WHERE chave = ?",
                  (*fields.values(), normalize_key(key)))
        return self.get(key)

    def record_activation(self, key: str, analyst: str, machine: str, version: str,
                          now: datetime) -> None:
        stamp = now.isoformat(timespec="seconds")
        self._run("INSERT INTO ativacoes VALUES (?,?,?,?,?,?) "
                  "ON CONFLICT(chave, analista, computador) DO UPDATE SET "
                  "ultima = excluded.ultima, versao = excluded.versao",
                  (normalize_key(key), analyst, machine, version, stamp, stamp))

    def active_analysts(self, key: str, now: datetime) -> set[str]:
        limit = (now - timedelta(days=SEAT_WINDOW_DAYS)).isoformat(timespec="seconds")
        rows = self._run("SELECT DISTINCT analista FROM ativacoes WHERE chave = ? AND ultima >= ?",
                         (normalize_key(key), limit))
        return {r["analista"] for r in rows}

    def activations(self, key: str) -> list[dict]:
        return [dict(r) for r in self._run(
            "SELECT analista, computador, versao, primeira, ultima FROM ativacoes "
            "WHERE chave = ? ORDER BY analista, computador", (normalize_key(key),))]
