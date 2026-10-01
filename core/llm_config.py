"""De onde vem a IA: OpenAI ou um servidor compatível (Ollama, LM Studio, Azure, gateway).

Servidores "compatíveis com a OpenAI" falam o mesmo protocolo; basta trocar o
endereço (`llm_base_url`). Com eles a chave é opcional (Ollama/LM Studio não
pedem) e os dados não precisam sair da rede da empresa.
"""
from __future__ import annotations

import os
from urllib.parse import urlparse

PROVIDERS = {
    "openai": "OpenAI",
    "compativel": "Servidor compatível (Ollama, LM Studio, Azure, gateway…)",
}
PLACEHOLDER_KEY = "nao-usada"  # servidores locais ignoram, mas o cliente exige algum valor


def is_compatible(settings) -> bool:
    return settings.llm_provider == "compativel" and bool(settings.llm_base_url.strip())


def api_key(settings) -> str | None:
    key = os.environ.get("OPENAI_API_KEY")
    if key:
        return key
    return PLACEHOLDER_KEY if is_compatible(settings) else None


def ai_configured(settings) -> bool:
    """Há como falar com uma IA? (chave da OpenAI ou servidor compatível configurado)."""
    return api_key(settings) is not None


def client_kwargs(settings) -> dict:
    """Parâmetros extras para ChatOpenAI/OpenAIEmbeddings/openai.OpenAI."""
    if not is_compatible(settings):
        return {}
    return {"base_url": settings.llm_base_url.strip().rstrip("/"), "api_key": api_key(settings)}


def missing_reason(settings) -> str:
    if settings.llm_provider == "compativel":
        return "servidor de IA não informado (Configurações → IA / RAG)"
    return "sem chave OpenAI (.env)"


def server_label(settings) -> str:
    """'OpenAI' ou o host do servidor compatível (para o status)."""
    if not is_compatible(settings):
        return "OpenAI"
    return urlparse(settings.llm_base_url.strip()).netloc or settings.llm_base_url.strip()
