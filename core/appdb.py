"""Banco de dados do SupAux (PostgreSQL): onde ficam os dados do próprio programa.

É um banco SEPARADO do banco do cliente que o SupAux consulta em leitura (`tools/database_tools.py`):
este aqui tem usuário com escrita, só para o schema do SupAux, e nunca é exposto à IA nem aos comandos
`/sql` e `/rodar`. Configuração em Configurações → Banco do SupAux (host, porta, banco, usuário, schema);
a senha fica no `.env` (`SUPAUX_APP_DB_PASSWORD`), como as demais.

Sem banco configurado, ou com ele fora do ar na abertura, o SupAux continua funcionando com os arquivos
em `data\\` (modo anterior) e avisa. O que ficou só em arquivo entra no banco com `/banco migrar`.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator

log = logging.getLogger(__name__)

PASSWORD_ENV = "SUPAUX_APP_DB_PASSWORD"
DSN_ENV = "SUPAUX_APP_DB_DSN"  # alternativa: string de conexão completa
DEFAULT_SCHEMA = "supaux"
CONNECT_TIMEOUT_S = 5
STATEMENT_TIMEOUT_MS = 15_000
DOWN_COOLDOWN_S = 20.0  # depois de uma queda, espera isto antes de tentar o servidor de novo
_SCHEMA_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_LOCK_KEY = 727_274  # trava de aviso do PostgreSQL: duas instâncias não migram ao mesmo tempo


class AppDbError(RuntimeError):
    """Falha ao falar com o banco do SupAux (mensagem já em português, pronta para o chat)."""


@dataclass(frozen=True)
class AppDbConfig:
    host: str = ""
    port: int = 5432
    database: str = "supaux"
    user: str = "supaux_app"
    schema: str = DEFAULT_SCHEMA
    sslmode: str = "prefer"

    @classmethod
    def from_settings(cls, s) -> "AppDbConfig":
        return cls(s.app_db_host.strip(), int(s.app_db_port), s.app_db_name.strip() or "supaux",
                   s.app_db_user.strip() or "supaux_app",
                   (s.app_db_schema.strip().lower() or DEFAULT_SCHEMA), s.app_db_sslmode.strip() or "prefer")

    @property
    def enabled(self) -> bool:
        return bool(self.host or os.environ.get(DSN_ENV, "").strip())

    def problem(self) -> str:
        """O que está errado na configuração ('' se está tudo certo para tentar conectar)."""
        if not self.enabled:
            return "o banco do SupAux não está configurado"
        if not _SCHEMA_RE.match(self.schema):
            return (f"nome de schema inválido: `{self.schema}` (use letras minúsculas, números e _, "
                    "começando por letra)")
        return ""

    def describe(self) -> str:
        if os.environ.get(DSN_ENV, "").strip() and not self.host:
            return f"{DSN_ENV} (schema {self.schema})"
        return f"{self.user}@{self.host}:{self.port}/{self.database} (schema {self.schema})"


# ------------------------------------ migrações ------------------------------------ #
# Cada migração roda uma vez, em ordem, dentro de uma transação. Nunca edite uma que já foi
# publicada: acrescente a próxima. O schema fica no search_path da conexão.
MIGRATIONS: list[tuple[int, str, str]] = [
    (1, "base", """
        CREATE TABLE estado (
            analista text NOT NULL,
            chave    text NOT NULL,
            valor    jsonb NOT NULL,
            atualizado timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (analista, chave)
        );
        CREATE TABLE arquivos_importados (
            hash       text PRIMARY KEY,
            origem     text NOT NULL,
            importado  timestamptz NOT NULL DEFAULT now()
        );
    """),
    (2, "lembretes_avaliacoes_uso", """
        CREATE TABLE lembretes (
            analista  text NOT NULL,
            numero    int  NOT NULL,
            quando    timestamp NOT NULL,
            texto     text NOT NULL,
            repeticao text NOT NULL DEFAULT '',
            criado    timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (analista, numero)
        );
        CREATE INDEX lembretes_quando ON lembretes (analista, quando);
        CREATE TABLE avaliacoes (
            id        bigserial PRIMARY KEY,
            analista  text NOT NULL,
            maquina   text NOT NULL DEFAULT '',
            quando    timestamp NOT NULL,
            avaliacao text NOT NULL,
            pergunta  text NOT NULL,
            resposta  text NOT NULL DEFAULT ''
        );
        CREATE INDEX avaliacoes_analista ON avaliacoes (analista, quando);
        CREATE TABLE uso_base (
            id       bigserial PRIMARY KEY,
            analista text NOT NULL,
            quando   timestamp NOT NULL,
            pergunta text NOT NULL,
            fontes   text[] NOT NULL DEFAULT '{}'
        );
        CREATE INDEX uso_base_analista ON uso_base (analista, quando);
        CREATE TABLE uso_ia (
            analista text NOT NULL,
            mes      text NOT NULL,
            entrada  bigint NOT NULL DEFAULT 0,
            saida    bigint NOT NULL DEFAULT 0,
            chamadas bigint NOT NULL DEFAULT 0,
            PRIMARY KEY (analista, mes)
        );
    """),
    (3, "notas_monitores_atalhos_consultas", """
        CREATE TABLE notas (
            id       bigserial PRIMARY KEY,
            chave    text NOT NULL,
            cliente  text NOT NULL,
            analista text NOT NULL,
            quando   timestamp NOT NULL,
            texto    text NOT NULL
        );
        CREATE INDEX notas_chave ON notas (chave, quando);
        CREATE TABLE monitores (
            analista        text NOT NULL,
            nome            text NOT NULL,
            intervalo_min   int  NOT NULL,
            params          jsonb NOT NULL DEFAULT '{}',
            ultima_execucao text NOT NULL DEFAULT '',
            ultimas_linhas  int  NOT NULL DEFAULT 0,
            assinatura      text NOT NULL DEFAULT '',
            ultimo_erro     text NOT NULL DEFAULT '',
            PRIMARY KEY (analista, nome)
        );
        CREATE TABLE atalhos (
            analista text NOT NULL,
            nome     text NOT NULL,
            comando  text NOT NULL,
            PRIMARY KEY (analista, nome)
        );
        CREATE TABLE consultas_executadas (
            id         bigserial PRIMARY KEY,
            analista   text NOT NULL,
            maquina    text NOT NULL DEFAULT '',
            quando     timestamp NOT NULL,
            origem     text NOT NULL,
            banco      text NOT NULL DEFAULT '',
            sql        text NOT NULL,
            parametros jsonb NOT NULL DEFAULT '{}',
            linhas     int,
            truncado   boolean NOT NULL DEFAULT false,
            ms         int NOT NULL DEFAULT 0,
            erro       text NOT NULL DEFAULT '',
            pessoal    boolean NOT NULL DEFAULT true
        );
        CREATE INDEX consultas_analista ON consultas_executadas (analista, quando);
    """),
    (4, "conversas", """
        CREATE TABLE conversas (
            analista   text NOT NULL,
            stem       text NOT NULL,
            iniciada   timestamp NOT NULL,
            atualizada timestamptz NOT NULL DEFAULT now(),
            texto      text NOT NULL DEFAULT '',
            PRIMARY KEY (analista, stem)
        );
        CREATE INDEX conversas_iniciada ON conversas (analista, iniciada);
    """),
    (5, "caixa_de_entrada", """
        CREATE TABLE caixa (
            id           bigserial PRIMARY KEY,
            remetente    text NOT NULL,
            destinatario text NOT NULL,
            quando       timestamp NOT NULL,
            tipo         text NOT NULL,
            texto        text NOT NULL,
            para_quando  text NOT NULL DEFAULT '',
            lido         boolean NOT NULL DEFAULT false,
            lido_em      timestamptz
        );
        CREATE INDEX caixa_destinatario ON caixa (destinatario, lido);
    """),
    (6, "lembrete_da_conversa", """
        ALTER TABLE lembretes ADD COLUMN conversa text NOT NULL DEFAULT '';
    """),
    (7, "satisfacao", """
        CREATE TABLE satisfacao (
            id         bigserial PRIMARY KEY,
            analista   text NOT NULL,
            maquina    text NOT NULL DEFAULT '',
            quando     timestamp NOT NULL,
            nota       smallint NOT NULL CHECK (nota BETWEEN 1 AND 5),
            comentario text NOT NULL DEFAULT '',
            conversa   text NOT NULL DEFAULT '',
            cliente    text NOT NULL DEFAULT ''
        );
        CREATE INDEX satisfacao_analista ON satisfacao (analista, quando);
    """),
]


def _friendly(exc: Exception) -> str:
    text = " ".join(str(exc).split())
    low = text.lower()
    if "password authentication failed" in low or "no password supplied" in low:
        return f"usuário ou senha recusados (confira {PASSWORD_ENV} no .env)"
    if "could not translate host name" in low or "name or service not known" in low:
        return "não encontrei o servidor (confira o host)"
    if "connection refused" in low or "timeout expired" in low or "timed out" in low:
        return "o servidor não respondeu (confira host, porta, rede e firewall)"
    if "does not exist" in low and "database" in low:
        return "o banco informado não existe no servidor"
    if "permission denied" in low:
        return f"o usuário não tem permissão neste banco ({text[:160]})"
    return text[:240] or exc.__class__.__name__


class AppDB:
    """Conexão única e segura entre threads (o chat e a bandeja usam a mesma), com reconexão."""

    def __init__(self, cfg: AppDbConfig, analyst: str, machine: str, password: str | None = None) -> None:
        self.cfg = cfg
        self.analyst = analyst
        self.machine = machine
        self._password = password
        self._conn = None
        self._lock = threading.RLock()
        self._down_until = 0.0  # depois de uma queda, não insiste por um tempo (a interface não congela)
        self._down_reason = ""

    # --------------------------------- conexão --------------------------------- #
    def _kwargs(self) -> dict[str, Any]:
        import psycopg
        from psycopg.rows import dict_row

        options = (f"-c search_path={self.cfg.schema},public -c application_name=SupAux "
                   f"-c statement_timeout={STATEMENT_TIMEOUT_MS}")
        extra = {"autocommit": True, "row_factory": dict_row, "connect_timeout": CONNECT_TIMEOUT_S,
                 "options": options}
        dsn = os.environ.get(DSN_ENV, "").strip()
        if dsn and not self.cfg.host:
            return {"conninfo": dsn, **extra}
        password = self._password if self._password is not None else os.environ.get(PASSWORD_ENV) or None
        kwargs = {"host": self.cfg.host, "port": self.cfg.port, "dbname": self.cfg.database,
                  "user": self.cfg.user, "sslmode": self.cfg.sslmode, **extra}
        if password:
            kwargs["password"] = password
        del psycopg
        return kwargs

    def connect(self) -> None:
        import psycopg

        problem = self.cfg.problem()
        if problem:
            raise AppDbError(problem)
        with self._lock:
            self.close()
            try:
                self._conn = psycopg.connect(**self._kwargs())
            except psycopg.Error as exc:
                self._conn = None
                raise AppDbError(_friendly(exc)) from exc

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:  # noqa: BLE001 - fechar é melhor esforço
                    pass
                self._conn = None

    @property
    def is_down(self) -> bool:
        """Caiu há pouco (e o SupAux está esperando para tentar de novo, gravando em arquivo)."""
        return time.monotonic() < self._down_until

    def _mark_down(self, reason: str) -> None:
        self._down_reason = f"banco do SupAux indisponível: {reason}"
        self._down_until = time.monotonic() + DOWN_COOLDOWN_S

    def _live(self):
        if self._conn is None or self._conn.closed:
            self.connect()
        return self._conn

    # ---------------------------------- consultas ---------------------------------- #
    def _run(self, action):
        import psycopg

        with self._lock:
            if time.monotonic() < self._down_until:
                raise AppDbError(self._down_reason)
            for attempt in (1, 2):
                try:
                    result = action(self._live())
                    self._down_until = 0.0
                    return result
                except AppDbError as exc:  # falha ao reconectar
                    self._mark_down(str(exc))
                    raise
                except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
                    self.close()
                    if attempt == 2:
                        self._mark_down(_friendly(exc))
                        raise AppDbError(self._down_reason) from exc
                except psycopg.Error as exc:
                    raise AppDbError(_friendly(exc)) from exc

    def execute(self, sql: str, params: Any = None) -> int:
        """Roda um comando; devolve quantas linhas afetou."""
        def action(conn):
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return cur.rowcount
        return self._run(action)

    def query(self, sql: str, params: Any = None) -> list[dict]:
        def action(conn):
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return cur.fetchall() if cur.description else []
        return self._run(action)

    def one(self, sql: str, params: Any = None) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def scalar(self, sql: str, params: Any = None) -> Any:
        row = self.one(sql, params)
        return next(iter(row.values())) if row else None

    @contextmanager
    def transaction(self) -> Iterator["Tx"]:
        """Várias instruções valendo todas ou nenhuma (e sem outra thread no meio)."""
        import psycopg

        with self._lock:
            try:
                conn = self._live()
                with conn.transaction():
                    yield Tx(conn)
            except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
                self.close()
                raise AppDbError(_friendly(exc)) from exc
            except psycopg.Error as exc:
                raise AppDbError(_friendly(exc)) from exc

    # ---------------------------------- esquema ---------------------------------- #
    def migrate(self) -> list[int]:
        """Cria o schema e aplica as migrações que faltam. Devolve as versões aplicadas agora."""
        import psycopg
        from psycopg import sql

        applied: list[int] = []
        with self._lock:
            try:
                conn = self._live()
                with conn.transaction():
                    cur = conn.cursor()
                    cur.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
                    cur.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(self.cfg.schema)))
                    cur.execute("CREATE TABLE IF NOT EXISTS schema_version (versao int PRIMARY KEY, "
                                "nome text NOT NULL, aplicada timestamptz NOT NULL DEFAULT now())")
                    cur.execute("SELECT coalesce(max(versao), 0) AS v FROM schema_version")
                    current = cur.fetchone()["v"]
                    for version, name, script in MIGRATIONS:
                        if version > current:
                            cur.execute(script)
                            cur.execute("INSERT INTO schema_version (versao, nome) VALUES (%s, %s)", (version, name))
                            applied.append(version)
            except psycopg.Error as exc:
                raise AppDbError(f"não foi possível preparar o banco: {_friendly(exc)}") from exc
        if applied:
            log.info("Banco do SupAux: migrações aplicadas %s", applied)
        return applied

    def schema_version(self) -> int:
        return int(self.scalar("SELECT coalesce(max(versao), 0) FROM schema_version") or 0)

    def status(self) -> dict:
        """Dados para `/banco`: versão do servidor, do esquema e quantas linhas há em cada tabela."""
        info = self.one("SELECT version() AS v, current_user AS u, "
                        "(SELECT rolsuper FROM pg_roles WHERE rolname = current_user) AS su") or {}
        tables = self.query("SELECT table_name AS t FROM information_schema.tables "
                            "WHERE table_schema = %s AND table_type = 'BASE TABLE' ORDER BY 1", (self.cfg.schema,))
        counts = {}
        for row in tables:
            name = row["t"]
            if name in ("schema_version",):
                continue
            counts[name] = int(self.scalar(f'SELECT count(*) FROM "{name}"') or 0)
        return {"servidor": " ".join(str(info.get("v", "")).split()[:2]), "usuario": info.get("u", ""),
                "superusuario": bool(info.get("su")), "versao": self.schema_version(),
                "ultima": MIGRATIONS[-1][0], "tabelas": counts}

    # ------------------------------ estado (chave/valor) ------------------------------ #
    def get_state(self, key: str, default: Any = None, analyst: str | None = None) -> Any:
        who = self.analyst if analyst is None else analyst  # "" = estado da equipe (de nenhum analista)
        row = self.one("SELECT valor FROM estado WHERE analista = %s AND chave = %s", (who, key))
        return row["valor"] if row else default

    def set_state(self, key: str, value: Any, analyst: str | None = None) -> None:
        from psycopg.types.json import Jsonb

        self.execute("INSERT INTO estado (analista, chave, valor) VALUES (%s, %s, %s) "
                     "ON CONFLICT (analista, chave) DO UPDATE SET valor = excluded.valor, atualizado = now()",
                     (self.analyst if analyst is None else analyst, key, Jsonb(value)))


class Tx:
    """Instruções dentro de `AppDB.transaction()`."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def execute(self, sql: str, params: Any = None) -> int:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.rowcount

    def query(self, sql: str, params: Any = None) -> list[dict]:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall() if cur.description else []

    def one(self, sql: str, params: Any = None) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None


# ------------------------------- banco em uso ------------------------------- #
# O agente abre o banco e o registra aqui; reminders, feedback etc. usam o banco em uso quando
# NÃO recebem um caminho de arquivo explícito (os testes e as exportações continuam com arquivos).
_current: AppDB | None = None


def current() -> AppDB | None:
    return _current


def set_current(db: AppDB | None) -> None:
    global _current
    if _current is not None and _current is not db:
        _current.close()
    _current = db


def backend(path, default) -> AppDB | None:
    """O banco a usar para um módulo cujo arquivo padrão é `default`: só se o chamador não escolheu outro."""
    return _current if (path is None or path == default) else None


# ------------------------------------ abertura ------------------------------------ #
def open_from_settings(settings, analyst: str | None = None, machine: str | None = None,
                       migrate: bool = True) -> tuple[AppDB | None, str]:
    """(banco pronto, '') ou (None, motivo). `motivo` vazio e banco None = não configurado."""
    cfg = AppDbConfig.from_settings(settings)
    if not cfg.enabled:
        return None, ""
    from core import team

    db = AppDB(cfg, analyst or team.user_name(), machine or team.machine_name())
    try:
        db.connect()
        if migrate:
            db.migrate()
    except AppDbError as exc:
        db.close()
        log.warning("Banco do SupAux indisponível: %s", exc)
        return None, str(exc)
    return db, ""
