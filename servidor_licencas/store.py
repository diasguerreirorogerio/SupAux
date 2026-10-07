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
CREATE TABLE IF NOT EXISTS pedidos (
    id TEXT PRIMARY KEY, tipo TEXT NOT NULL, chave TEXT NOT NULL DEFAULT '',
    cliente TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '', plano TEXT NOT NULL,
    vagas INTEGER NOT NULL, periodo TEXT NOT NULL, valor_centavos INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pendente', preferencia TEXT NOT NULL DEFAULT '',
    pagamento TEXT NOT NULL DEFAULT '', criado TEXT NOT NULL, pago_em TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS testes (
    maquina TEXT PRIMARY KEY, analista TEXT NOT NULL, computador TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '', inicio TEXT NOT NULL, validade TEXT NOT NULL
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

    def close(self) -> None:
        """Fecha o banco (necessário antes de trocar o arquivo no Windows, por exemplo ao restaurar)."""
        with self._lock:
            self._db.close()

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

    def claim_seat(self, key: str, analyst: str, machine: str, version: str, now: datetime,
                   seats: int) -> tuple[bool, set[str]]:
        """Confere a vaga E registra a ativação numa operação só (sem brecha entre uma coisa e outra).

        Duas pessoas novas pedindo ao mesmo tempo, com uma vaga sobrando, não passam as duas.
        Devolve (conseguiu, analistas em uso)."""
        key = normalize_key(key)
        limit = (now - timedelta(days=SEAT_WINDOW_DAYS)).isoformat(timespec="seconds")
        stamp = now.isoformat(timespec="seconds")
        with self._lock:
            rows = self._db.execute("SELECT DISTINCT analista FROM ativacoes WHERE chave = ? AND ultima >= ?",
                                    (key, limit)).fetchall()
            in_use = {r["analista"] for r in rows}
            if analyst not in in_use and len(in_use) >= seats:
                return False, in_use
            self._db.execute("INSERT INTO ativacoes VALUES (?,?,?,?,?,?) "
                             "ON CONFLICT(chave, analista, computador) DO UPDATE SET "
                             "ultima = excluded.ultima, versao = excluded.versao",
                             (key, analyst, machine, version, stamp, stamp))
            self._db.commit()
        return True, in_use | {analyst}

    def active_analysts(self, key: str, now: datetime) -> set[str]:
        limit = (now - timedelta(days=SEAT_WINDOW_DAYS)).isoformat(timespec="seconds")
        rows = self._run("SELECT DISTINCT analista FROM ativacoes WHERE chave = ? AND ultima >= ?",
                         (normalize_key(key), limit))
        return {r["analista"] for r in rows}

    def activations(self, key: str) -> list[dict]:
        return [dict(r) for r in self._run(
            "SELECT analista, computador, versao, primeira, ultima FROM ativacoes "
            "WHERE chave = ? ORDER BY analista, computador", (normalize_key(key),))]

    # ------------------------------ pedidos (pagamento) ------------------------------ #
    def create_order(self, order: dict, now: datetime) -> dict:
        self._run("INSERT INTO pedidos (id, tipo, chave, cliente, email, plano, vagas, periodo, "
                  "valor_centavos, criado) VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (order["id"], order["tipo"], order.get("chave", ""), order.get("cliente", ""),
                   order.get("email", ""), order["plano"], order["vagas"], order["periodo"],
                   order["valor_centavos"], now.isoformat(timespec="seconds")))
        return self.get_order(order["id"])  # type: ignore[return-value]

    def orders_for_key(self, key: str) -> list[dict]:
        return [dict(r) for r in self._run(
            "SELECT id, tipo, plano, vagas, periodo, valor_centavos, status, criado, pago_em "
            "FROM pedidos WHERE chave = ? AND status != 'falhou' ORDER BY criado DESC",
            (normalize_key(key),))]

    def get_order(self, order_id: str) -> dict | None:
        rows = self._run("SELECT * FROM pedidos WHERE id = ?", (order_id,))
        return dict(rows[0]) if rows else None

    def list_orders(self) -> list[dict]:
        return [dict(r) for r in self._run("SELECT * FROM pedidos ORDER BY criado, id")]

    def set_preference(self, order_id: str, preference: str) -> None:
        self._run("UPDATE pedidos SET preferencia = ? WHERE id = ?", (preference, order_id))

    def set_order_status(self, order_id: str, status: str) -> None:
        self._run("UPDATE pedidos SET status = ? WHERE id = ?", (status, order_id))

    def fulfill_order(self, order_id: str, payment_id: str, expires: date,
                      now: datetime) -> dict | None:
        """Marca o pedido como pago E cria/estende a licença, numa transação só.

        Devolve a licença, ou None se o pedido já tinha sido tratado (pagamento repetido)."""
        with self._lock:
            order = self._db.execute("SELECT * FROM pedidos WHERE id = ?", (order_id,)).fetchone()
            if order is None or order["status"] != "pendente":
                return None
            stamp = now.isoformat(timespec="seconds")
            key = order["chave"]
            if order["tipo"] == "nova":
                key = new_key()
                self._db.execute("INSERT INTO licencas VALUES (?,?,?,?,?,?,?,?)",
                                 (key, order["cliente"], order["email"], order["plano"],
                                  order["vagas"], expires.isoformat(), "ativa", stamp))
            else:
                self._db.execute("UPDATE licencas SET validade = ?, situacao = 'ativa', vagas = ? "
                                 "WHERE chave = ?", (expires.isoformat(), order["vagas"], key))
            self._db.execute("UPDATE pedidos SET status = 'pago', chave = ?, pagamento = ?, "
                             "pago_em = ? WHERE id = ?", (key, payment_id, stamp, order_id))
            self._db.commit()
        return self.get(key)

    # ------------------------------ teste grátis (um por computador) ------------------------------ #
    def trial_for(self, machine: str) -> dict | None:
        rows = self._run("SELECT * FROM testes WHERE maquina = ?", (machine,))
        return dict(rows[0]) if rows else None

    def create_trial(self, machine: str, analyst: str, computer: str, email: str,
                     start: date, expires: date) -> dict:
        """Cria o teste do computador; se já existir (corrida entre dois pedidos), devolve o existente."""
        self._run("INSERT OR IGNORE INTO testes VALUES (?,?,?,?,?,?)",
                  (machine, analyst, computer, email, start.isoformat(), expires.isoformat()))
        return self.trial_for(machine)  # type: ignore[return-value]

    def all_activations(self) -> list[dict]:
        return [dict(r) for r in self._run("SELECT * FROM ativacoes")]

    def list_trials(self) -> list[dict]:
        return [dict(r) for r in self._run("SELECT * FROM testes ORDER BY inicio, maquina")]
