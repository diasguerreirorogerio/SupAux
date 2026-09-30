"""Configurações persistentes da aplicação (não sensíveis).

Preferências de UI e parâmetros de conexão ficam no QSettings (registro do
Windows / ~/.config no Linux). Segredos (API keys, senhas) NUNCA são gravados
aqui: eles vêm exclusivamente do arquivo .env / variáveis de ambiente.
"""
from __future__ import annotations

from dataclasses import dataclass, fields

from PyQt6.QtCore import QSettings

ORG_NAME = "SupAux"
APP_NAME = "SupAux"
APP_DISPLAY_NAME = "SupAux - Suporte Técnico"
APP_VERSION = "0.12.0"


@dataclass
class AppSettings:
    # Geral
    hotkey: str = "<ctrl>+<shift>+<space>"
    hotkey_enabled: bool = True
    clipboard_hotkey: str = "<ctrl>+<alt>+<space>"  # perguntar sobre o texto copiado
    show_tray_notifications: bool = True
    save_history: bool = True  # salva as conversas em data/conversas/
    auto_reindex: bool = True  # reindexa sozinho quando a pasta de documentos muda
    theme: str = "escuro"      # "escuro" ou "claro"
    font_size: int = 10        # pt; Ctrl+/Ctrl- no chat
    # LLM
    llm_provider: str = "openai"
    llm_model: str = "gpt-4.1-mini"
    llm_temperature: float = 0.1
    mask_personal_data: bool = True  # LGPD: mascara CPF, e-mail etc. antes de enviar à IA
    # RAG
    knowledge_base_dir: str = "data/knowledge_base"
    team_folder: str = ""  # pasta de rede da equipe: <pasta>/consultas e <pasta>/modelos
    embedding_model: str = "text-embedding-3-small"
    # Banco de dados
    pg_host: str = "localhost"
    pg_port: int = 5432
    pg_database: str = "suporte"
    pg_user: str = "readonly_user"
    pg_statement_timeout_ms: int = 5000
    pg_max_rows: int = 200
    # Perfis (Produção, Homologação...): os pg_* acima espelham o perfil ativo
    db_profiles_json: str = ""
    active_db_profile: str = "Padrão"
    # E-mail
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_use_tls: bool = True
    smtp_from: str = ""
    email_default_to: str = ""
    email_allowed_domains: str = ""  # ex.: "empresa.com, cliente.com.br"; vazio = qualquer

    @classmethod
    def load(cls) -> "AppSettings":
        qs = QSettings(ORG_NAME, APP_NAME)
        values = {}
        for f in fields(cls):
            default = getattr(cls, f.name)
            raw = qs.value(f.name, default)
            values[f.name] = _coerce(raw, type(default))
        return cls(**values)

    def save(self) -> None:
        qs = QSettings(ORG_NAME, APP_NAME)
        for f in fields(self):
            qs.setValue(f.name, getattr(self, f.name))
        qs.sync()


def _coerce(raw, target: type):
    """QSettings devolve strings em alguns backends (ex.: INI); normaliza o tipo."""
    if isinstance(raw, target):
        return raw
    if target is bool:
        return str(raw).strip().lower() in ("1", "true", "yes", "sim")
    try:
        return target(raw)
    except (TypeError, ValueError):
        return raw
