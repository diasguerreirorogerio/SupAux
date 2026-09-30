"""Biblioteca de consultas de diagnóstico salvas (`data/consultas/*.sql`).

Cada arquivo é uma consulta SELECT. A primeira linha de comentário vira a
descrição, e parâmetros são escritos como `:nome`, por exemplo:

    -- Situação de login de um usuário (bloqueio e expiração de senha)
    SELECT login, bloqueado_ate, senha_expira_em FROM usuarios WHERE login = :login

Uso: `/consultas` lista, `/rodar usuario_bloqueado login=maria` executa. A IA
também pode listá-las e executá-las. Tudo passa pela mesma validação read-only.
"""
from __future__ import annotations

import logging
import shlex
from dataclasses import dataclass
from pathlib import Path

from tools import database_tools as db

log = logging.getLogger(__name__)

QUERIES_DIR = Path("data/consultas")


@dataclass
class SavedQuery:
    name: str
    description: str
    sql: str
    params: list[str]

    def usage(self) -> str:
        args = " ".join(f"{p}=…" for p in self.params)
        return f"/rodar {self.name}" + (f" {args}" if args else "")


def load_saved_queries(directory: Path = QUERIES_DIR) -> dict[str, SavedQuery]:
    queries: dict[str, SavedQuery] = {}
    if not directory.exists():
        return queries
    for path in sorted(directory.rglob("*.sql")):
        try:
            sql = path.read_text(encoding="utf-8-sig").strip()
            description = ""
            for line in sql.splitlines():
                if line.strip().startswith("--"):
                    description = line.strip().lstrip("-").strip()
                    break
            params = db.query_parameters(sql)
            db.validate_select(sql)  # consulta inválida/perigosa nem entra na lista
        except (OSError, db.QueryRejected) as exc:
            log.warning("Consulta salva ignorada (%s): %s", path.name, exc)
            continue
        queries[path.stem] = SavedQuery(path.stem, description, sql, params)
    return queries


def format_catalog(queries: dict[str, SavedQuery]) -> str:
    if not queries:
        return (f"Nenhuma consulta salva. Crie arquivos `.sql` em `{QUERIES_DIR}` "
                "(a primeira linha `-- comentário` vira a descrição; parâmetros como `:nome`).")
    lines = ["| Consulta | Descrição | Como usar |", "|---|---|---|"]
    for q in queries.values():
        lines.append(f"| `{q.name}` | {q.description or '—'} | `{q.usage()}` |")
    return "\n".join(lines)


def parse_run_args(arg: str) -> tuple[str, dict[str, str]]:
    """'usuario_bloqueado login="maria silva"' -> ('usuario_bloqueado', {'login': 'maria silva'})"""
    try:
        parts = shlex.split(arg)
    except ValueError as exc:
        raise db.QueryRejected(f"argumentos inválidos: {exc}") from exc
    if not parts:
        raise db.QueryRejected("informe o nome da consulta. Veja `/consultas`.")
    values = {}
    for item in parts[1:]:
        key, sep, value = item.partition("=")
        if not sep or not key:
            raise db.QueryRejected(f"use nome=valor (recebido: {item})")
        values[key] = value
    return parts[0], values


def run_saved(name: str, values: dict, cfg: db.DbConfig,
              queries: dict[str, SavedQuery] | None = None) -> db.QueryResult:
    queries = load_saved_queries() if queries is None else queries
    query = queries.get(name)
    if query is None:
        raise db.QueryRejected(f"consulta `{name}` não encontrada. Veja `/consultas`.")
    return db.run_readonly_query(query.sql, cfg, {k: str(v) for k, v in values.items()})
