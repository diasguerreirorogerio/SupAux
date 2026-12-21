"""Configurações persistentes da aplicação (não sensíveis).

Preferências de UI e parâmetros de conexão ficam no QSettings (registro do
Windows / ~/.config no Linux). Segredos (API keys, senhas) NUNCA são gravados
aqui: eles vêm exclusivamente do arquivo .env / variáveis de ambiente.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from PyQt6.QtCore import QSettings

ORG_NAME = "SupAux"
APP_NAME = "SupAux"
APP_DISPLAY_NAME = "SupAux - Suporte Técnico"
APP_VERSION = "0.103.0"


@dataclass
class AppSettings:
    # Geral
    hotkey: str = "<ctrl>+<shift>+<space>"
    hotkey_enabled: bool = True
    clipboard_hotkey: str = "<ctrl>+<alt>+<space>"  # perguntar sobre o texto copiado
    record_pause_hotkey: str = "<ctrl>+<alt>+p"  # pausa/continua a gravação (só enquanto grava)
    show_tray_notifications: bool = True
    check_source_updates: bool = True  # instalação pelo código-fonte: avisa versão nova no GitHub
    save_history: bool = True  # salva as conversas em data/conversas/
    history_retention_days: int = 0  # apaga conversas mais antigas que isso (0 = nunca)
    attendance_goal_minutes: int = 0  # meta de tempo por atendimento no /relatorio (0 = sem meta)
    managed_system: str = "NCA ADM"  # /versao: o sistema dos clientes cuja versão é acompanhada
    visit_reminder_minutes: int = 60  # /visita: lembrete antes da visita (0 = sem lembrete)
    hours_warn_percent: int = 80  # banco de horas (/horas): avisa quando o cliente passa desse % (0 = não avisa)
    deadline_warn_percent: int = 80  # avisa quando o atendimento passa desse % da meta ou do prazo do cliente (0 = não avisa)
    satisfaction_survey: bool = True  # /encerrar monta o pedido de nota (1 a 5) para o cliente
    satisfaction_link: str = ""  # formulário da empresa; aceita {analista}, {cliente}, {atendimento}
    rgconnect_domain: str = "rgconnect.internal"  # /acessar: nome sem ponto ganha este domínio
    rgconnect_panel_url: str = ""  # endereço do painel do RGConnect, mostrado no /acessar
    dictation_enabled: bool = True  # botão 🎤 do chat
    dictation_model: str = "whisper-1"  # modelo de transcrição na IA (OpenAI ou servidor compatível)
    dictation_local_model: str = ""  # faster-whisper (opcional), ex.: "small"; vazio = só pela IA
    ocr_tesseract_path: str = ""  # Tesseract para ler prints sem IA (vazio = procura sozinho)
    team_retention_days: int = 0  # pasta da equipe: auditoria e itens lidos próprios (0 = nunca)
    auto_reindex: bool = True  # reindexa sozinho quando a pasta de documentos muda
    theme: str = "escuro"      # "escuro" ou "claro"
    font_size: int = 10        # pt; Ctrl+/Ctrl- no chat
    chat_on_top: bool = False  # 📌 janela do chat sempre por cima das outras
    # LLM
    llm_provider: str = "openai"   # "openai" ou "compativel" (Ollama, LM Studio, Azure…)
    llm_base_url: str = ""          # endereço do servidor compatível, ex.: http://localhost:11434/v1
    llm_model: str = "gpt-4.1-mini"
    llm_temperature: float = 0.1
    mask_personal_data: bool = True  # LGPD: mascara CPF, e-mail etc. antes de enviar à IA
    # RAG
    knowledge_base_dir: str = "data/knowledge_base"
    team_defaults_hash: str = ""  # última configuracao_padrao.json da equipe aplicada (estado local)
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
    ticket_webhook_url: str = ""  # sistema de chamados (POST JSON); token em TICKET_TOKEN (.env)
    email_allowed_domains: str = ""  # ex.: "empresa.com, cliente.com.br"; vazio = qualquer
    auto_report_channel: str = ""  # relatório do mês no dia 1: "" (desligado), "email", "celular" ou "ambos"
    auto_report_to: str = ""       # e-mail do relatório automático (vazio = destinatário padrão)
    # Banco do próprio SupAux (PostgreSQL central: conversas, lembretes, notas...); senha em SUPAUX_APP_DB_PASSWORD (.env)
    app_db_host: str = ""            # vazio = sem banco: usa os arquivos em data\\
    app_db_port: int = 5432
    app_db_name: str = "supaux"
    app_db_user: str = "supaux_app"
    app_db_schema: str = "supaux"
    app_db_sslmode: str = "prefer"
    # Avisos no celular (/celular): token do bot em SUPAUX_TELEGRAM_TOKEN e chave do WhatsApp em
    # SUPAUX_WHATSAPP_API_KEY (.env)
    phone_telegram_chat: str = ""        # id da conversa (ou @canal) que recebe; vazio = sem Telegram
    phone_whatsapp_provider: str = ""    # "", "callmebot" ou "evolution"
    phone_whatsapp_number: str = ""      # DDI + DDD + número, ex.: 5562999998888
    phone_whatsapp_url: str = ""         # só Evolution API: endereço do servidor
    phone_whatsapp_instance: str = ""    # só Evolution API: instância conectada que envia
    phone_alert_events: str = "lembretes,monitores,equipe"
    business_hours: str = "seg-sex 08:00-18:00"  # fora disso, avisos da equipe só para quem está de plantão (/plantao)
    telegram_questions: bool = False  # o bot do Telegram responde perguntas usando só a base de conhecimento
    telegram_allowed_chats: str = ""  # ids que podem perguntar (vazio = só o id dos avisos)
    telegram_store_down: bool = False  # aviso de offline do RGConnect encaminhado ao bot abre atendimento
    # Fiscal (/sefaz)
    sefaz_uf: str = "GO"             # UF conferida pelo /sefaz
    sefaz_nfce_url: str = ""         # serviço da NFC-e da UF; vazio = endereço conhecido (GO)
    sefaz_watch_minutes: int = 0     # vigia da SEFAZ (/sefaz vigiar): a cada N min; 0 = desligado
    cert_alert_days: str = "30,7"    # /certificados: avisa com esses dias de antecedência (vazio = só no dia)
    cnpj_lookup_url: str = "https://brasilapi.com.br/api/cnpj/v1/{cnpj}"  # /cnpj: consulta pública (vazio = só o dígito)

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


# Preferências pessoais de cada analista: não vão para o arquivo da equipe
PERSONAL_FIELDS = frozenset({"hotkey", "hotkey_enabled", "clipboard_hotkey", "theme",
                             "font_size", "show_tray_notifications", "chat_on_top",
                             "team_defaults_hash", "phone_telegram_chat",
                             "phone_whatsapp_number", "phone_alert_events", "ocr_tesseract_path",
                             "sefaz_watch_minutes", "auto_report_channel", "auto_report_to",
                             "telegram_questions", "telegram_allowed_chats", "telegram_store_down"})
EXPORT_TAG = "SupAux-configuracoes"


def export_settings(settings: AppSettings, path: Path) -> int:
    """Grava as configurações da equipe em JSON (sem senhas: elas ficam no .env)."""
    data = {k: v for k, v in asdict(settings).items() if k not in PERSONAL_FIELDS}
    payload = {"formato": EXPORT_TAG, "versao": APP_VERSION, "configuracoes": data}
    Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(data)


def import_settings(path: Path, base: AppSettings) -> tuple[AppSettings, list[str]]:
    """Aplica um arquivo exportado sobre `base`. Devolve (novas configurações, campos alterados).

    Campos desconhecidos e preferências pessoais são ignorados; valores com tipo
    errado mantêm o atual. Levanta ValueError se o arquivo não for do SupAux."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"não foi possível ler o arquivo: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("formato") != EXPORT_TAG \
            or not isinstance(payload.get("configuracoes"), dict):
        raise ValueError("o arquivo não é uma exportação de configurações do SupAux")
    current = asdict(base)
    changed = []
    for f in fields(AppSettings):
        if f.name in PERSONAL_FIELDS or f.name not in payload["configuracoes"]:
            continue
        default = current[f.name]
        value = _coerce(payload["configuracoes"][f.name], type(default))
        if not isinstance(value, type(default)):
            continue
        if value != default:
            current[f.name] = value
            changed.append(f.name)
    return AppSettings(**current), changed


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
