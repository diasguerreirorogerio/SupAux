"""Consultas de diagnóstico no PostgreSQL — estritamente read-only.

Defesa em camadas (qualquer uma sozinha já bloquearia uma escrita):
1. `validate_select`: parser SQL (sqlglot) exige exatamente UMA instrução do
   tipo SELECT/UNION/VALUES e varre a árvore inteira recusando DML/DDL (inclusive
   dentro de CTEs), SELECT ... INTO, FOR UPDATE/SHARE e funções perigosas
   (pg_sleep, dblink, lo_*, pg_read_file, set_config, nextval, ...).
2. Sessão aberta com `default_transaction_read_only=on`, transação marcada
   READ ONLY e sempre desfeita com ROLLBACK ao final.
3. `statement_timeout` e limite de linhas retornadas.
4. (Recomendado, no servidor) usuário com GRANT apenas de SELECT.
"""
from __future__ import annotations

import contextvars
import logging
import os
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Callable

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

log = logging.getLogger(__name__)
logging.getLogger("sqlglot").setLevel(logging.ERROR)  # silencia avisos de "Command"

MAX_CELL_CHARS = 200

# Nós da árvore que representam escrita, DDL, controle de sessão ou comandos opacos
_FORBIDDEN_NODES: tuple[type[exp.Expression], ...] = tuple(
    getattr(exp, name) for name in (
        "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "AlterColumn",
        "TruncateTable", "Grant", "Revoke", "Copy", "Command", "Set", "Transaction",
        "Commit", "Rollback", "Into", "Lock", "LoadData", "Use", "Analyze", "Pragma",
        "Call", "Execute", "Refresh", "Comment", "Cache", "Uncache", "Kill",
    ) if hasattr(exp, name)
)

_FORBIDDEN_FUNCTIONS = {
    # Negação de serviço / controle de sessões
    "pg_sleep", "pg_sleep_for", "pg_sleep_until", "pg_terminate_backend",
    "pg_cancel_backend", "pg_reload_conf", "pg_rotate_logfile", "pg_promote",
    "pg_advisory_lock", "pg_advisory_xact_lock", "pg_try_advisory_lock",
    # Acesso a arquivos do servidor / large objects
    "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "pg_stat_file",
    "pg_ls_logdir", "pg_ls_waldir", "pg_ls_tmpdir", "lo_import", "lo_export",
    "lo_create", "lo_unlink", "lo_put", "lo_from_bytea",
    # Efeitos colaterais
    "set_config", "nextval", "setval", "txid_current", "pg_switch_wal",
    "pg_create_restore_point", "pg_start_backup", "pg_stop_backup",
    "pg_backup_start", "pg_backup_stop", "pg_notify", "query_to_xml",
    "pg_logical_emit_message", "pg_replication_origin_create",
    # Conexões externas
    "dblink", "dblink_exec", "dblink_connect", "dblink_send_query",
}
_FORBIDDEN_FUNCTION_PREFIXES = ("dblink", "lo_", "pg_advisory", "pg_replication", "pg_create_")

_ALLOWED_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except, exp.Values, exp.Subquery)


class QueryRejected(ValueError):
    """Consulta recusada pela validação read-only."""


class DatabaseUnavailable(RuntimeError):
    """Banco não configurado ou inacessível."""


@dataclass
class DbConfig:
    host: str
    port: int
    database: str
    user: str
    statement_timeout_ms: int = 5000
    max_rows: int = 200
    connect_timeout_s: int = 5
    password_env: str = "PG_PASSWORD"  # variável do .env com a senha deste perfil
    profile: str = ""

    @classmethod
    def from_settings(cls, s) -> "DbConfig":
        """Configuração do perfil ativo (os campos pg_* espelham o perfil em uso)."""
        from core.db_profiles import password_env_var

        profile = getattr(s, "active_db_profile", "") or ""
        return cls(s.pg_host, s.pg_port, s.pg_database, s.pg_user,
                   s.pg_statement_timeout_ms, s.pg_max_rows,
                   password_env=password_env_var(profile) if profile else "PG_PASSWORD",
                   profile=profile)

    def password(self) -> str | None:
        # senha própria do perfil; sem ela, a PG_PASSWORD geral
        return os.environ.get(self.password_env) or os.environ.get("PG_PASSWORD") or None


# --------------------------------------------------------------------------- #
# Validação
# --------------------------------------------------------------------------- #
def validate_select(sql: str) -> str:
    """Retorna a consulta normalizada ou levanta QueryRejected."""
    sql = (sql or "").strip()
    if not sql:
        raise QueryRejected("consulta vazia.")
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except ParseError as exc:
        raise QueryRejected(f"SQL inválido ou não suportado: {str(exc).splitlines()[0]}") from exc
    if len(statements) != 1:
        raise QueryRejected("envie exatamente UMA instrução por vez.")

    tree = statements[0]
    if not isinstance(tree, _ALLOWED_ROOTS):
        raise QueryRejected(f"apenas SELECT é permitido (recebido: {tree.key.upper()}).")

    for node in tree.walk():
        if isinstance(node, _FORBIDDEN_NODES):
            raise QueryRejected(f"instrução/cláusula não permitida: {node.key.upper()}.")
        if isinstance(node, exp.Func):
            name = _function_name(node)
            if name in _FORBIDDEN_FUNCTIONS or name.startswith(_FORBIDDEN_FUNCTION_PREFIXES):
                raise QueryRejected(f"função não permitida: {name}().")
        if isinstance(node, exp.Select) and node.args.get("locks"):
            raise QueryRejected("SELECT ... FOR UPDATE/SHARE não é permitido.")
    return tree.sql(dialect="postgres")


def _function_name(node: exp.Func) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.name).lower()
    return node.sql_name().lower()


# --------------------------------------------------------------------------- #
# Execução
# --------------------------------------------------------------------------- #
@dataclass
class QueryResult:
    columns: list[str]
    rows: list[tuple]
    truncated: bool

    def to_markdown(self) -> str:
        if not self.columns:
            return "*Consulta executada; nenhuma coluna retornada.*"
        if not self.rows:
            return "*Nenhuma linha retornada.*"
        header = "| " + " | ".join(self.columns) + " |"
        sep = "|" + "---|" * len(self.columns)
        body = ["| " + " | ".join(_cell(v) for v in row) + " |" for row in self.rows]
        text = "\n".join([header, sep, *body])
        note = f"\n\n*{len(self.rows)} linha(s)"
        note += " — resultado truncado pelo limite configurado.*" if self.truncated else ".*"
        return text + note


def _cell(value) -> str:
    if value is None:
        return "NULL"
    text = str(value).replace("|", "\\|").replace("\n", " ")
    return text if len(text) <= MAX_CELL_CHARS else text[:MAX_CELL_CHARS] + "…"


def _connect(cfg: DbConfig):
    import psycopg

    options = (f"-c default_transaction_read_only=on "
               f"-c statement_timeout={int(cfg.statement_timeout_ms)} "
               f"-c idle_in_transaction_session_timeout=30000")
    dsn = os.environ.get("PG_DSN")
    try:
        if dsn:
            conn = psycopg.connect(dsn, options=options, connect_timeout=cfg.connect_timeout_s,
                                   application_name="SupAux")
        else:
            if not cfg.host or not cfg.database:
                raise DatabaseUnavailable("banco não configurado (Configurações → Banco de dados).")
            conn = psycopg.connect(
                host=cfg.host, port=cfg.port, dbname=cfg.database, user=cfg.user,
                password=cfg.password(), options=options,
                connect_timeout=cfg.connect_timeout_s, application_name="SupAux",
            )
    except psycopg.OperationalError as exc:
        raise DatabaseUnavailable(f"não foi possível conectar ao PostgreSQL: {exc}".strip()) from exc
    conn.read_only = True
    return conn


def query_parameters(sql: str) -> list[str]:
    """Nomes dos parâmetros `:nome` de uma consulta, na ordem em que aparecem."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except ParseError as exc:
        raise QueryRejected(f"SQL inválido: {str(exc).splitlines()[0]}") from exc
    return list(dict.fromkeys(p.name for p in tree.find_all(exp.Placeholder) if p.name))


def _bind_named(sql: str, values: dict) -> tuple[str, dict]:
    """Valida e converte `:nome` em `%(nome)s` (psycopg), sem interpolar valores no SQL.

    Os valores seguem separados até o driver, então não há risco de SQL injection.
    """
    validate_select(sql)
    tree = sqlglot.parse_one(sql, read="postgres")
    names = query_parameters(sql)
    missing = [n for n in names if n not in values]
    if missing:
        raise QueryRejected("informe o(s) parâmetro(s): " + ", ".join(missing))
    markers = {n: f"__supaux_param_{i}__" for i, n in enumerate(names)}
    for node in list(tree.find_all(exp.Placeholder)):
        if node.name in markers:
            node.replace(exp.Var(this=markers[node.name]))
    # Com parâmetros, o psycopg interpreta '%': literais como LIKE 'a%' precisam de '%%'
    text = tree.sql(dialect="postgres").replace("%", "%%")
    for name, marker in markers.items():
        text = text.replace(marker, f"%({name})s")
    return text, {n: values[n] for n in names}


# Registro das consultas (`/consultas-executadas`): só as pedidas pelo analista ou pela IA,
# marcadas com `audited(origem)`; consultas internas (catálogo, check-up…) não entram.
_audit_source: contextvars.ContextVar[str | None] = contextvars.ContextVar("supaux_audit",
                                                                           default=None)
audit_hook: Callable[..., None] | None = None


@contextmanager
def audited(source: str):
    token = _audit_source.set(source)
    try:
        yield
    finally:
        _audit_source.reset(token)


def _notify_audit(sql, params, cfg, started, result=None, error=None) -> None:
    source = _audit_source.get()
    if source is None or audit_hook is None:
        return
    try:
        audit_hook(source=source, sql=sql, params=params if isinstance(params, dict) else None,
                   profile=getattr(cfg, "profile", ""), result=result, error=error,
                   elapsed_ms=int((time.monotonic() - started) * 1000))
    except Exception:  # noqa: BLE001 - o registro nunca pode quebrar a consulta
        log.debug("Falha ao registrar consulta", exc_info=True)


def run_readonly_query(sql: str, cfg: DbConfig, params: tuple | dict | None = None) -> QueryResult:
    """Valida e executa. `params` como dict preenche parâmetros `:nome` da consulta.

    Levanta QueryRejected, DatabaseUnavailable ou psycopg.Error.
    """
    started = time.monotonic()
    try:
        result = _run_readonly_query(sql, cfg, params)
    except Exception as exc:
        _notify_audit(sql, params, cfg, started, error=str(exc).strip().splitlines()[0]
                      if str(exc).strip() else type(exc).__name__)
        raise
    _notify_audit(sql, params, cfg, started, result=result)
    return result


def _run_readonly_query(sql: str, cfg: DbConfig, params: tuple | dict | None = None) -> QueryResult:
    if isinstance(params, dict):
        safe_sql, params = _bind_named(sql, params)
    else:
        safe_sql = validate_select(sql)
    conn = _connect(cfg)
    try:
        with conn.cursor() as cur:
            cur.execute(safe_sql, params)
            columns = [d.name for d in cur.description] if cur.description else []
            rows = cur.fetchmany(cfg.max_rows + 1) if columns else []
        return QueryResult(columns, [tuple(r) for r in rows[:cfg.max_rows]],
                           len(rows) > cfg.max_rows)
    finally:
        conn.rollback()
        conn.close()


def explain_query(sql: str, cfg: DbConfig, params: dict | None = None) -> dict:
    """Plano estimado do PostgreSQL (`EXPLAIN (FORMAT JSON)`, SEM `ANALYZE`): o banco só
    planeja, não executa a consulta. A consulta passa pela mesma validação do `/sql`."""
    if params:
        safe_sql, params = _bind_named(sql, params)
    else:
        names = query_parameters(sql)
        if names:
            raise QueryRejected("informe o(s) parâmetro(s): " + ", ".join(names))
        safe_sql = validate_select(sql)
    conn = _connect(cfg)
    try:
        with conn.cursor() as cur:
            cur.execute("EXPLAIN (FORMAT JSON) " + safe_sql, params or None)
            plan = cur.fetchone()[0]
        if isinstance(plan, str):  # driver sem conversão automática de json
            import json
            plan = json.loads(plan)
        return plan[0]["Plan"]
    finally:
        conn.rollback()
        conn.close()


# --------------------------------------------------------------------------- #
# Consultas prontas para exploração do schema
# --------------------------------------------------------------------------- #
def list_tables(cfg: DbConfig, schema: str | None = None) -> QueryResult:
    sql = ("SELECT table_schema, table_name, table_type FROM information_schema.tables "
           "WHERE table_schema NOT IN ('pg_catalog', 'information_schema')")
    params: tuple = ()
    if schema:
        sql += " AND table_schema = %s"
        params = (schema,)
    sql += " ORDER BY table_schema, table_name"
    return run_readonly_query(sql, cfg, params)


def table_names(cfg: DbConfig, schema: str | None = None) -> list[str]:
    """Nomes de tabela (sem o schema) visíveis, para sugestões e autocompletar."""
    result = list_tables(cfg, schema)
    return sorted({str(r[1]) for r in result.rows})


def describe_table(cfg: DbConfig, table: str) -> QueryResult:
    schema, _, name = table.rpartition(".")
    sql = ("SELECT column_name, data_type, is_nullable, column_default "
           "FROM information_schema.columns WHERE table_name = %s")
    params: tuple = (name,)
    if schema:
        sql += " AND table_schema = %s"
        params += (schema,)
    sql += " ORDER BY ordinal_position"
    return run_readonly_query(sql, cfg, params)


def safe_run(fn, *args, keep: Callable[[QueryResult], None] | None = None) -> str:
    """Executa e devolve texto (para tools/comandos) — nunca propaga exceção.

    `keep` recebe o resultado bruto (ex.: para `/exportar` depois)."""
    try:
        result = fn(*args)
        if keep is not None:
            keep(result)
        return result.to_markdown()
    except QueryRejected as exc:
        return f"⛔ Consulta bloqueada: {exc}"
    except DatabaseUnavailable as exc:
        return f"⚠ Banco indisponível: {exc}"
    except Exception as exc:  # noqa: BLE001 - erros SQL (coluna inexistente, timeout...)
        log.warning("Erro na consulta: %s", exc)
        return f"⚠ Erro ao executar a consulta: {str(exc).strip()}"
