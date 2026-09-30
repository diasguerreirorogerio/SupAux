"""Testes de conexão usados pelo diálogo de Configurações.

Cada função devolve (ok, mensagem) e nunca levanta exceção. Nenhuma delas
altera dados: o teste da OpenAI gera no máximo alguns tokens, o do banco só
executa SELECTs e o do SMTP autentica sem enviar e-mail.
"""
from __future__ import annotations

import os
import smtplib
import ssl

from core.config import AppSettings
from rag.ingestion import describe_error
from tools import database_tools as db

Result = tuple[bool, str]


def check_openai(settings: AppSettings, api_key: str | None = None) -> Result:
    """Testa a chave informada (assistente de primeiro uso) ou a do .env/ambiente."""
    api_key = api_key or os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return False, "OPENAI_API_KEY não encontrada no arquivo .env."
    try:
        import openai

        client = openai.OpenAI(api_key=api_key, timeout=20, max_retries=0)
        # Uma geração mínima é o único jeito de detectar conta sem crédito
        client.chat.completions.create(
            model=settings.llm_model,
            messages=[{"role": "user", "content": "ping"}],
            max_completion_tokens=16,
        )
        client.embeddings.create(model=settings.embedding_model, input="ping")
    except Exception as exc:  # noqa: BLE001
        return False, f"Falhou: {describe_error(exc)}."
    return True, f"OK: modelo {settings.llm_model} e embeddings respondendo."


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
