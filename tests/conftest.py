import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

SAMPLE_DOCS = {
    "manual_login.md": (
        "# Manual do ERP\n\n## Erro 1045 — Acesso negado\n\n"
        "Ocorre quando a conta é bloqueada após 5 tentativas de senha inválida. "
        "Verifique o campo bloqueado_ate na tabela usuarios.\n"
    ),
    "notas_versao.txt": (
        "NOTAS DE VERSÃO 4.2\n- Correção da nota fiscal rejeitada com código 539 "
        "(duplicidade) após cancelamento.\n"
    ),
    "scripts/sessoes.sql": (
        "-- Sessões travadas há mais de 5 minutos\n"
        "SELECT pid, state, query FROM pg_stat_activity WHERE state <> 'idle';\n"
    ),
}


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    """Diretório isolado com uma base de conhecimento de exemplo (índice em data/index)."""
    kb = tmp_path / "data" / "knowledge_base"
    for rel, text in SAMPLE_DOCS.items():
        path = kb / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def no_openai_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def openai_quota_error():
    import httpx
    import openai

    request = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    return openai.RateLimitError(
        "You exceeded your current quota",
        response=httpx.Response(429, request=request),
        body={"code": "insufficient_quota", "type": "insufficient_quota"},
    )


def pg_settings():
    """Config do PostgreSQL de teste via ambiente (CI); None se não houver."""
    host = os.environ.get("SUPAUX_TEST_PG_HOST")
    if not host:
        return None
    return {
        "host": host,
        "port": int(os.environ.get("SUPAUX_TEST_PG_PORT", "5432")),
        "database": os.environ.get("SUPAUX_TEST_PG_DB", "suporte"),
        "readonly_user": os.environ.get("SUPAUX_TEST_PG_READONLY_USER", "leitor"),
        "admin_user": os.environ.get("SUPAUX_TEST_PG_ADMIN_USER", "postgres"),
    }
