"""Envio de e-mails técnicos / logs de atendimento.

Salvaguardas:
- Todo envio passa por uma confirmação explícita do usuário na GUI (callback
  `confirm`), com pré-visualização de destinatários, assunto e corpo. Sem
  callback, o envio é negado.
- Validação de endereços, limite de destinatários e lista opcional de domínios
  permitidos (evita que um documento malicioso induza o envio para fora).
- Credenciais SMTP apenas via .env (SMTP_USER / SMTP_PASSWORD).
"""
from __future__ import annotations

import logging
import mimetypes
import os
import re
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

MAX_RECIPIENTS = 10
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024  # a maioria dos servidores recusa acima de 20-25 MB
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


@dataclass
class EmailDraft:
    to: list[str]
    subject: str
    body: str
    attachment_name: str | None = None
    attachment_text: str | None = None
    attachment_path: str | None = None  # arquivo binário (ex.: vídeo da gravação da tela)


@dataclass
class SmtpConfig:
    host: str
    port: int
    use_tls: bool
    sender: str
    allowed_domains: list[str]

    @classmethod
    def from_settings(cls, s) -> "SmtpConfig":
        domains = [d.strip().lower().lstrip("@") for d in s.email_allowed_domains.split(",")
                   if d.strip()]
        return cls(s.smtp_host, s.smtp_port, s.smtp_use_tls, s.smtp_from, domains)


class EmailError(RuntimeError):
    pass


ConfirmFn = Callable[[EmailDraft], bool]


def parse_recipients(raw: str | list[str]) -> list[str]:
    items = raw if isinstance(raw, list) else re.split(r"[,;\s]+", raw or "")
    return [i.strip() for i in items if i and i.strip()]


def validate_draft(draft: EmailDraft, cfg: SmtpConfig) -> None:
    if not draft.to:
        raise EmailError("informe ao menos um destinatário.")
    if len(draft.to) > MAX_RECIPIENTS:
        raise EmailError(f"máximo de {MAX_RECIPIENTS} destinatários por envio.")
    for addr in draft.to:
        if not _EMAIL_RE.match(addr):
            raise EmailError(f"endereço inválido: {addr}")
        domain = addr.rsplit("@", 1)[1].lower()
        if cfg.allowed_domains and domain not in cfg.allowed_domains:
            raise EmailError(f"domínio não permitido: {domain} "
                             f"(permitidos: {', '.join(cfg.allowed_domains)}).")
    if not draft.subject.strip():
        raise EmailError("assunto vazio.")
    if "\n" in draft.subject or "\r" in draft.subject:
        raise EmailError("assunto não pode conter quebras de linha.")
    if draft.attachment_path:
        path = Path(draft.attachment_path)
        if not path.is_file():
            raise EmailError(f"anexo não encontrado: {path.name}")
        size = path.stat().st_size
        if size > MAX_ATTACHMENT_BYTES:
            raise EmailError(f"o anexo {path.name} tem {size / 1024 / 1024:.1f} MB e o limite é "
                             f"{MAX_ATTACHMENT_BYTES // 1024 // 1024} MB. Grave um trecho menor "
                             "(use a pausa) ou deixe o arquivo na pasta da equipe e mande o caminho.")


def send_email(draft: EmailDraft, cfg: SmtpConfig, confirm: ConfirmFn | None) -> str:
    """Valida, pede confirmação e envia. Retorna mensagem de status (nunca levanta)."""
    try:
        validate_draft(draft, cfg)
        if not cfg.host or not cfg.sender:
            raise EmailError("SMTP não configurado (Configurações → E-mail).")
        if confirm is None or not confirm(draft):
            return "✋ Envio cancelado pelo usuário."
        _deliver(draft, cfg)
    except EmailError as exc:
        return f"⚠ E-mail não enviado: {exc}"
    except (smtplib.SMTPException, OSError) as exc:
        log.warning("Falha SMTP: %s", exc)
        return f"⚠ Falha ao enviar o e-mail: {exc}"
    log.info("E-mail enviado para %s: %s", draft.to, draft.subject)
    return f"✅ E-mail enviado para {', '.join(draft.to)}."


def _deliver(draft: EmailDraft, cfg: SmtpConfig) -> None:
    msg = EmailMessage()
    msg["From"] = cfg.sender
    msg["To"] = ", ".join(draft.to)
    msg["Subject"] = draft.subject.strip()
    msg["X-Mailer"] = "SupAux"
    msg.set_content(draft.body)
    if draft.attachment_text:
        msg.add_attachment(draft.attachment_text.encode("utf-8"), maintype="text",
                           subtype="plain", filename=draft.attachment_name or "anexo.txt")
    if draft.attachment_path:
        path = Path(draft.attachment_path)
        kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        maintype, subtype = kind.split("/", 1)
        msg.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype, filename=path.name)

    user, password = os.environ.get("SMTP_USER"), os.environ.get("SMTP_PASSWORD")
    context = ssl.create_default_context()
    if cfg.port == 465:
        server: smtplib.SMTP = smtplib.SMTP_SSL(cfg.host, cfg.port, timeout=20, context=context)
    else:
        server = smtplib.SMTP(cfg.host, cfg.port, timeout=20)
    with server:
        if cfg.port != 465 and cfg.use_tls:
            server.starttls(context=context)
        if user:
            server.login(user, password or "")
        server.send_message(msg)
