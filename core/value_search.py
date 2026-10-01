"""`/onde-esta <valor>`: em que tabelas e colunas do banco aparece um valor.

Para quando o analista tem só um código de cliente, número de pedido ou e-mail e
não sabe em que tabela procurar. Só SELECTs (validados como qualquer `/sql`), uma
leitura por tabela, com limites para não pesar no banco:
- só colunas de texto (e numéricas, se o valor for um número; uuid, se parecer uuid);
- tabelas grandes ficam de fora (estimativa do próprio PostgreSQL) e são listadas;
- tempo total e número de tabelas limitados; cada consulta respeita o statement_timeout.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Callable

from tools import database_tools as db

MAX_TABLE_ROWS = 500_000
MAX_TABLES = 150
TIME_BUDGET_S = 60.0
MAX_MATCHES_SHOWN = 30

TEXT_TYPES = {"text", "character varying", "character", "citext", "name"}
NUMBER_TYPES = {"smallint", "integer", "bigint", "numeric"}
_NUMBER = re.compile(r"^-?\d+(\.\d+)?$")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)

COLUMNS_SQL = (
    "SELECT c.table_schema, c.table_name, c.column_name, c.data_type, "
    "COALESCE(cl.reltuples, -1)::bigint AS linhas "
    "FROM information_schema.columns c "
    "JOIN information_schema.tables t ON t.table_schema = c.table_schema "
    "AND t.table_name = c.table_name AND t.table_type = 'BASE TABLE' "
    "LEFT JOIN pg_namespace n ON n.nspname = c.table_schema "
    "LEFT JOIN pg_class cl ON cl.relnamespace = n.oid AND cl.relname = c.table_name "
    "WHERE c.table_schema NOT IN ('pg_catalog', 'information_schema') "
    "ORDER BY c.table_schema, c.table_name, c.ordinal_position")


@dataclass
class Table:
    schema: str
    name: str
    rows: int
    columns: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return self.name if self.schema == "public" else f"{self.schema}.{self.name}"


@dataclass
class SearchResult:
    matches: list[tuple[Table, str, int]] = field(default_factory=list)  # tabela, coluna, qtd
    searched: int = 0
    skipped_big: list[Table] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    stopped: str = ""  # motivo de ter parado antes do fim


def quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def searchable_types(value: str) -> set[str]:
    types = set(TEXT_TYPES)
    if _NUMBER.match(value):
        types |= NUMBER_TYPES
    if _UUID.match(value):
        types.add("uuid")
    return types


def candidate_tables(columns: db.QueryResult, value: str, schema: str = "") -> list[Table]:
    types = searchable_types(value)
    tables: dict[tuple[str, str], Table] = {}
    for table_schema, table_name, column, data_type, rows in columns.rows:
        if schema and table_schema.lower() != schema.lower():
            continue
        if data_type not in types:
            continue
        key = (table_schema, table_name)
        tables.setdefault(key, Table(table_schema, table_name, int(rows))).columns.append(column)
    return list(tables.values())


def count_sql(table: Table) -> str:
    """Uma leitura da tabela contando, por coluna, as linhas iguais ao valor (`:valor`)."""
    parts = [f"SUM(CASE WHEN {quote(c)}::text = :valor THEN 1 ELSE 0 END) AS {quote(c)}"
             for c in table.columns]
    return f"SELECT {', '.join(parts)} FROM {quote(table.schema)}.{quote(table.name)}"


def search(value: str, cfg: db.DbConfig, schema: str = "", *,
           runner: Callable = db.run_readonly_query, progress: Callable[[str], None] = None,
           cancelled: Callable[[], bool] = lambda: False,
           clock: Callable[[], float] = time.monotonic) -> SearchResult:
    """Levanta DatabaseUnavailable sem conexão; os demais erros ficam por tabela."""
    tables = candidate_tables(runner(COLUMNS_SQL, cfg), value, schema)
    result = SearchResult()
    result.skipped_big = [t for t in tables if t.rows > MAX_TABLE_ROWS]
    pending = [t for t in tables if t.rows <= MAX_TABLE_ROWS]
    if len(pending) > MAX_TABLES:
        result.stopped = (f"só as primeiras {MAX_TABLES} de {len(pending)} tabelas foram "
                          "verificadas; informe o schema para restringir")
        pending = pending[:MAX_TABLES]
    deadline = clock() + TIME_BUDGET_S
    for i, table in enumerate(pending, 1):
        if cancelled():
            result.stopped = "busca interrompida"
            break
        if clock() > deadline:
            result.stopped = (f"tempo limite de {TIME_BUDGET_S:.0f}s atingido "
                              f"({i - 1} de {len(pending)} tabelas verificadas)")
            break
        if progress:
            progress(f"Procurando em {table.label} ({i}/{len(pending)})")
        try:
            counts = runner(count_sql(table), cfg, {"valor": value})
        except db.DatabaseUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - sem permissão, timeout… segue nas outras
            result.errors.append(f"{table.label}: {str(exc).strip().splitlines()[0]}")
            continue
        result.searched += 1
        for column, count in zip(counts.columns, counts.rows[0] if counts.rows else []):
            if count:
                result.matches.append((table, column, int(count)))
    return result


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def report(value: str, result: SearchResult) -> str:
    lines = [f"## Onde aparece “{value}”", ""]
    if result.matches:
        lines += ["| Tabela | Coluna | Linhas |", "|---|---|---|"]
        for table, column, count in result.matches[:MAX_MATCHES_SHOWN]:
            lines.append(f"| `{table.label}` | `{column}` | {count} |")
        if len(result.matches) > MAX_MATCHES_SHOWN:
            lines.append(f"\n*… e mais {len(result.matches) - MAX_MATCHES_SHOWN} coluna(s).*")
        table, column, _ = result.matches[0]
        lines += ["", "Para ver as linhas: `/sql SELECT * FROM "
                      f"{quote(table.schema)}.{quote(table.name)} WHERE {quote(column)}::text = "
                      f"{_literal(value)} LIMIT 20`"]
    else:
        lines.append(f"Nenhuma ocorrência exata em {result.searched} tabela(s) verificada(s).")
    notes = [f"{result.searched} tabela(s) verificada(s), comparação exata "
             "(maiúsculas e espaços contam)."]
    if result.skipped_big:
        names = ", ".join(f"`{t.label}`" for t in result.skipped_big[:10])
        more = f" e mais {len(result.skipped_big) - 10}" if len(result.skipped_big) > 10 else ""
        notes.append(f"Tabelas grandes (mais de {MAX_TABLE_ROWS:,} linhas) ficaram de fora: "
                     .replace(",", ".") + names + more + ". Procure nelas com `/sql` e um filtro.")
    if result.stopped:
        notes.append(f"⚠ Parou antes do fim: {result.stopped}.")
    if result.errors:
        notes.append("⚠ Não foi possível ler: " + "; ".join(result.errors[:5]))
    return "\n".join(lines + [""] + [f"*{n}*" for n in notes])
