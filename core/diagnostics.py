"""Testes de conexão usados pelo diálogo de Configurações.

Cada função devolve (ok, mensagem) e nunca levanta exceção. Nenhuma delas
altera dados: o teste da OpenAI gera no máximo alguns tokens, o do banco só
executa SELECTs e o do SMTP autentica sem enviar e-mail.
"""
from __future__ import annotations

import os
import smtplib
import ssl

from core import llm_config
from core.config import AppSettings
from rag.ingestion import describe_error
from tools import database_tools as db

Result = tuple[bool, str]


def _client(settings: AppSettings, api_key: str | None = None):
    import openai

    extra = llm_config.client_kwargs(settings)
    key = api_key or extra.pop("api_key", None) or llm_config.api_key(settings)
    return openai.OpenAI(api_key=key, timeout=20, max_retries=0, **extra)


def check_openai(settings: AppSettings, api_key: str | None = None) -> Result:
    """Testa a chave informada (assistente de primeiro uso), a do .env ou o servidor compatível."""
    if not (api_key or llm_config.ai_configured(settings)):
        return False, ("Informe o endereço do servidor de IA." if settings.llm_provider == "compativel"
                       else "OPENAI_API_KEY não encontrada no arquivo .env.")
    where = llm_config.server_label(settings)
    try:
        client = _client(settings, api_key)
        # Uma geração mínima é o único jeito de detectar conta sem crédito
        client.chat.completions.create(
            model=settings.llm_model,
            messages=[{"role": "user", "content": "ping"}],
            max_completion_tokens=16,
        )
        client.embeddings.create(model=settings.embedding_model, input="ping")
    except Exception as exc:  # noqa: BLE001
        return False, f"Falhou ({where}): {describe_error(exc)}."
    return True, f"OK ({where}): modelo {settings.llm_model} e embeddings respondendo."


def list_models(settings: AppSettings) -> tuple[bool, list[str] | str]:
    """Modelos oferecidos pelo servidor (útil no Ollama/LM Studio): (ok, nomes | erro)."""
    if not llm_config.ai_configured(settings):
        return False, "Configure a chave da OpenAI ou o endereço do servidor primeiro."
    try:
        names = sorted(m.id for m in _client(settings).models.list())
    except Exception as exc:  # noqa: BLE001
        return False, f"Não foi possível listar os modelos: {describe_error(exc)}."
    return (True, names) if names else (False, "O servidor não informou nenhum modelo.")


def check_postgres(settings: AppSettings) -> Result:
    cfg = db.DbConfig.from_settings(settings)
    try:
        version = db.run_readonly_query("SELECT version()", cfg).rows[0][0]
        info = db.run_readonly_query(
            "SELECT current_user, current_setting('transaction_read_only'), "
            "(SELECT rolsuper FROM pg_roles WHERE rolname = current_user), "
            "(SELECT count(*) FROM information_schema.table_privileges "
            " WHERE grantee = current_user "
            " AND privilege_type IN ('INSERT', 'UPDATE', 'DELETE', 'TRUNCATE'))",
            cfg,
        ).rows[0]
    except (db.QueryRejected, db.DatabaseUnavailable) as exc:
        return False, str(exc)
    except Exception as exc:  # noqa: BLE001
        return False, f"Erro: {str(exc).strip()}"

    user, read_only, is_super, write_grants = info
    short_version = " ".join(version.split()[:2])  # "PostgreSQL 16.4"
    msg = f"Conectado como {user} ({short_version}). Sessão read-only: {read_only}."
    if is_super or write_grants:
        # Ainda seguro (a sessão é read-only), mas o ideal é um usuário só com SELECT
        msg += (f"\n⚠ Recomendado usar um usuário só com SELECT: este "
                f"{'é superusuário' if is_super else f'tem {write_grants} permissão(ões) de escrita'}.")
    return True, msg


def check_appdb(settings: AppSettings) -> Result:
    """Testa o banco do próprio SupAux: conecta, confere o schema e as permissões (sem criar nada)."""
    from core import appdb

    cfg = appdb.AppDbConfig.from_settings(settings)
    problem = cfg.problem()
    if problem:
        return False, ("Informe o host do banco do SupAux." if not cfg.enabled
                       else problem[0].upper() + problem[1:] + ".")
    from core import team

    db_ = appdb.AppDB(cfg, team.user_name(), team.machine_name())
    try:
        db_.connect()
        info = db_.one("SELECT version() AS v, current_user AS u, "
                       "has_database_privilege(current_user, current_database(), 'CREATE') AS can_create, "
                       "EXISTS (SELECT 1 FROM information_schema.schemata WHERE schema_name = %s) AS has_schema",
                       (cfg.schema,))
        version = db_.scalar("SELECT coalesce(max(versao), 0) FROM schema_version") if info["has_schema"] else None
    except appdb.AppDbError as exc:
        if "schema_version" in str(exc):  # schema existe mas ainda sem tabelas
            version = 0
        else:
            return False, str(exc)
    finally:
        db_.close()
    short = " ".join(str(info["v"]).split()[:2])
    if not info["has_schema"]:
        if not info["can_create"]:
            return False, (f"Conectado como {info['u']} ({short}), mas o schema `{cfg.schema}` não existe e este "
                           "usuário não pode criá-lo: peça ao administrador (veja docs/BANCO_DE_DADOS.md).")
        return True, (f"Conectado como {info['u']} ({short}). O schema `{cfg.schema}` ainda não existe: "
                      "será criado quando você salvar e reabrir o SupAux.")
    return True, (f"Conectado como {info['u']} ({short}). Schema `{cfg.schema}` na versão {version or 0} "
                  f"(a mais nova é {appdb.MIGRATIONS[-1][0]}).")


def check_smtp(settings: AppSettings) -> Result:
    if not settings.smtp_host:
        return False, "Informe o servidor SMTP."
    user, password = os.environ.get("SMTP_USER"), os.environ.get("SMTP_PASSWORD")
    context = ssl.create_default_context()
    try:
        if settings.smtp_port == 465:
            server: smtplib.SMTP = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port,
                                                   timeout=15, context=context)
        else:
            server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15)
        with server:
            if settings.smtp_port != 465 and settings.smtp_use_tls:
                server.starttls(context=context)
            if user:
                server.login(user, password or "")
            server.noop()
    except smtplib.SMTPAuthenticationError:
        return False, "Servidor respondeu, mas usuário/senha (SMTP_USER/SMTP_PASSWORD) foram recusados."
    except (smtplib.SMTPException, OSError) as exc:
        return False, f"Falhou: {exc}"
    auth = f"autenticado como {user}" if user else "sem autenticação (SMTP_USER vazio)"
    return True, f"OK: {settings.smtp_host}:{settings.smtp_port}, {auth}. Nenhum e-mail foi enviado."
