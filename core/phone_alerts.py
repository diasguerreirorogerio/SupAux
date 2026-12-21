"""Avisos no celular pelo Telegram e/ou WhatsApp (`/celular`).

Lembretes que tocam, monitores que encontram algo e recados da equipe (`/avisar-equipe`,
atendimentos passados por colegas) também chegam no celular, para quem saiu da frente do
computador. Nada é enviado durante o "Não perturbe".

Configuração (Configurações → Celular) e segredos no `.env`:
    SUPAUX_TELEGRAM_TOKEN     token do bot criado com o @BotFather
    SUPAUX_WHATSAPP_API_KEY   chave da CallMeBot ou a apikey da Evolution API

WhatsApp segue o mesmo padrão do RGConnect: CallMeBot (grátis, só para o seu próprio
número) ou Evolution API (hospedada por você, com uma instância conectada que envia).

O texto sai sem formatação e, com "mascarar dados pessoais" ligado, com CPF, e-mail,
telefone etc. mascarados, como no envio à IA.
"""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from core.privacy import mask_sensitive

log = logging.getLogger(__name__)

TELEGRAM_TOKEN_ENV = "SUPAUX_TELEGRAM_TOKEN"
WHATSAPP_KEY_ENV = "SUPAUX_WHATSAPP_API_KEY"
WHATSAPP_PROVIDERS = ("callmebot", "evolution")
PROVIDER_LABELS = {"callmebot": "CallMeBot", "evolution": "Evolution API"}
# tipo de aviso -> nome mostrado; a configuração guarda as chaves separadas por vírgula
EVENTS = {"lembretes": "lembretes", "monitores": "monitores", "equipe": "recados da equipe"}
DEFAULT_EVENTS = ",".join(EVENTS)
TIMEOUT_S = 15
MAX_CHARS = 1000

_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")


@dataclass
class PhoneConfig:
    telegram_chat: str = ""
    telegram_token: str = ""
    whatsapp_provider: str = ""
    whatsapp_phone: str = ""
    whatsapp_key: str = ""
    whatsapp_url: str = ""
    whatsapp_instance: str = ""
    events: frozenset = frozenset(EVENTS)
    mask: bool = True

    @classmethod
    def from_settings(cls, settings, env=None) -> "PhoneConfig":
        env = os.environ if env is None else env
        events = frozenset(e.strip() for e in str(settings.phone_alert_events).split(",")
                           if e.strip() in EVENTS)
        return cls(
            telegram_chat=str(settings.phone_telegram_chat).strip(),
            telegram_token=str(env.get(TELEGRAM_TOKEN_ENV, "")).strip(),
            whatsapp_provider=str(settings.phone_whatsapp_provider).strip().lower(),
            whatsapp_phone=re.sub(r"\D", "", str(settings.phone_whatsapp_number)),
            whatsapp_key=str(env.get(WHATSAPP_KEY_ENV, "")).strip(),
            whatsapp_url=str(settings.phone_whatsapp_url).strip().rstrip("/"),
            whatsapp_instance=str(settings.phone_whatsapp_instance).strip(),
            events=events,
            mask=bool(getattr(settings, "mask_personal_data", True)),
        )

    # ------------------------------- situação ------------------------------- #
    @property
    def telegram_wanted(self) -> bool:
        return bool(self.telegram_chat)

    @property
    def whatsapp_wanted(self) -> bool:
        return bool(self.whatsapp_provider)

    def telegram_problem(self) -> str:
        if not self.telegram_wanted:
            return ""
        if not self.telegram_token:
            return f"falta o token do bot em {TELEGRAM_TOKEN_ENV} no .env"
        if not re.fullmatch(r"-?\d+|@\w{4,}", self.telegram_chat):
            return "o id da conversa do Telegram deve ser um número (ex.: 123456789) ou @canal"
        return ""

    def whatsapp_problem(self) -> str:
        provider = self.whatsapp_provider
        if not provider:
            return ""
        if provider not in WHATSAPP_PROVIDERS:
            return f"serviço de WhatsApp \"{provider}\" não existe (use CallMeBot ou Evolution API)"
        if len(self.whatsapp_phone) < 10:
            return "número do WhatsApp vazio ou curto demais (use DDI + DDD + número, ex.: 5562999998888)"
        if not self.whatsapp_key:
            return f"falta a chave em {WHATSAPP_KEY_ENV} no .env"
        if provider == "evolution" and not re.match(r"https?://", self.whatsapp_url):
            return "endereço da Evolution API vazio ou sem http(s)://"
        if provider == "evolution" and not self.whatsapp_instance:
            return "nome da instância da Evolution API vazio"
        return ""

    @property
    def telegram_on(self) -> bool:
        return self.telegram_wanted and not self.telegram_problem()

    @property
    def whatsapp_on(self) -> bool:
        return self.whatsapp_wanted and not self.whatsapp_problem()

    @property
    def enabled(self) -> bool:
        return self.telegram_on or self.whatsapp_on

    def wants(self, event: str) -> bool:
        return self.enabled and event in self.events

    def problems(self) -> list[str]:
        out = []
        if self.telegram_problem():
            out.append(f"Telegram: {self.telegram_problem()}")
        if self.whatsapp_problem():
            out.append(f"WhatsApp: {self.whatsapp_problem()}")
        return out

    def channels(self) -> list[str]:
        names = []
        if self.telegram_on:
            names.append("Telegram")
        if self.whatsapp_on:
            names.append(f"WhatsApp ({PROVIDER_LABELS[self.whatsapp_provider]})")
        return names

    def scrub(self, text: str) -> str:
        """A chave e o token nunca aparecem numa mensagem de erro."""
        text = str(text)
        for secret in (self.telegram_token, self.whatsapp_key):
            if secret:
                text = text.replace(secret, "***").replace(urllib.parse.quote(secret, safe=""), "***")
        return text


# --------------------------------- texto ----------------------------------- #
def plain_text(markdown: str, whatsapp: bool = False) -> str:
    """Markdown do chat -> texto simples. No WhatsApp, **negrito** vira *negrito*."""
    text = _LINK.sub(r"\1", str(markdown or ""))
    text = text.replace("**", "*" if whatsapp else "").replace("`", "")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS - 1].rstrip() + "…"
    return text


def _prepare(text: str, cfg: PhoneConfig) -> str:
    text = mask_sensitive(text) if cfg.mask else text
    return f"SupAux: {text}"


# --------------------------------- envio ----------------------------------- #
def _telegram(text: str, cfg: PhoneConfig, opener) -> tuple[bool, str]:
    body = json.dumps({"chat_id": cfg.telegram_chat, "text": plain_text(text),
                       "disable_web_page_preview": True}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{cfg.telegram_token}/sendMessage", data=body,
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "SupAux"},
        method="POST")
    try:
        with opener(request, timeout=TIMEOUT_S) as response:
            data = json.loads(response.read(64 * 1024).decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        hint = {401: " (token do bot inválido)", 400: " (confira o id da conversa e se você já "
                "mandou uma mensagem para o bot)", 403: " (o bot foi bloqueado ou saiu do grupo)",
                404: " (token do bot inválido)"}.get(exc.code, "")
        return False, f"o Telegram respondeu {exc.code}{hint}"
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return False, f"não foi possível falar com o Telegram: {getattr(exc, 'reason', exc)}"
    if not data.get("ok", False):
        return False, f"o Telegram recusou: {data.get('description', 'sem motivo')}"
    return True, "enviado"


def _whatsapp(text: str, cfg: PhoneConfig, opener) -> tuple[bool, str]:
    text = plain_text(text, whatsapp=True)
    if cfg.whatsapp_provider == "callmebot":
        query = urllib.parse.urlencode({"phone": f"+{cfg.whatsapp_phone}", "text": text,
                                        "apikey": cfg.whatsapp_key})
        request = urllib.request.Request(f"https://api.callmebot.com/whatsapp.php?{query}",
                                         headers={"User-Agent": "SupAux"}, method="GET")
    else:
        body = json.dumps({"number": cfg.whatsapp_phone, "text": text}, ensure_ascii=False)
        request = urllib.request.Request(
            f"{cfg.whatsapp_url}/message/sendText/{urllib.parse.quote(cfg.whatsapp_instance, safe='')}",
            data=body.encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json; charset=utf-8", "apikey": cfg.whatsapp_key,
                     "User-Agent": "SupAux"})
    try:
        with opener(request, timeout=TIMEOUT_S) as response:
            raw = response.read(64 * 1024).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        hint = " (confira a chave)" if exc.code in (401, 403) else ""
        return False, f"o WhatsApp ({PROVIDER_LABELS[cfg.whatsapp_provider]}) respondeu {exc.code}{hint}"
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return False, (f"não foi possível falar com o {PROVIDER_LABELS[cfg.whatsapp_provider]}: "
                       f"{getattr(exc, 'reason', exc)}")
    # a CallMeBot responde 200 com uma página de texto mesmo quando recusa
    if cfg.whatsapp_provider == "callmebot" and re.search(
            r"apikey is invalid|not (yet )?activated|\berror\b", raw, re.I):
        summary = re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", raw)).strip()[:160]
        return False, f"a CallMeBot recusou: {summary}"
    return True, "enviado"


def send(text: str, cfg: PhoneConfig, opener=None) -> list[tuple[str, bool, str]]:
    """Envia para cada canal ligado. Nunca lança: [(canal, ok, detalhe)]."""
    opener = opener or urllib.request.urlopen
    text = _prepare(text, cfg)
    results = []
    for name, on, fn in (("Telegram", cfg.telegram_on, _telegram),
                         ("WhatsApp", cfg.whatsapp_on, _whatsapp)):
        if not on:
            continue
        try:
            ok, detail = fn(text, cfg, opener)
        except Exception as exc:  # noqa: BLE001 - aviso no celular nunca derruba o app
            ok, detail = False, f"erro inesperado: {exc}"
        detail = cfg.scrub(detail)
        if not ok:
            log.warning("Aviso no celular (%s) não enviado: %s", name, detail)
        results.append((name, ok, detail))
    return results


def notify(event: str, text: str, settings, env=None, opener=None) -> list[tuple[str, bool, str]]:
    """Envia `text` se este tipo de aviso estiver ligado ([] quando não está)."""
    cfg = PhoneConfig.from_settings(settings, env)
    if not cfg.wants(event):
        return []
    return send(text, cfg, opener)


def failures(results: list[tuple[str, bool, str]]) -> str:
    return "; ".join(f"{name}: {detail}" for name, ok, detail in results if not ok)


# ------------------------------ teste e status ------------------------------ #
TEST_MESSAGE = "teste dos avisos no celular. Se chegou, está tudo certo."


def check(settings, env=None, opener=None) -> tuple[bool, str]:
    """Botão "Enviar teste" das Configurações e `/celular testar`: (ok, mensagem)."""
    cfg = PhoneConfig.from_settings(settings, env)
    problems = cfg.problems()
    if not cfg.enabled:
        return False, "; ".join(problems) or "nenhum canal configurado (Telegram ou WhatsApp)"
    results = send(TEST_MESSAGE, cfg, opener)
    sent = [name for name, ok, _ in results if ok]
    failed = failures(results)
    parts = []
    if sent:
        parts.append(f"teste enviado por {' e '.join(sent)}")
    if failed:
        parts.append(failed)
    parts += problems
    return bool(sent) and not failed and not problems, "; ".join(parts)


def status(settings, env=None) -> str:
    cfg = PhoneConfig.from_settings(settings, env)
    if not cfg.telegram_wanted and not cfg.whatsapp_wanted:
        return ("📱 **Avisos no celular desligados.** Configure em Configurações → Celular: Telegram "
                f"(id da conversa e o token do bot em `{TELEGRAM_TOKEN_ENV}` no .env) ou WhatsApp "
                f"(CallMeBot ou Evolution API, chave em `{WHATSAPP_KEY_ENV}`). Depois, "
                "`/celular testar`.")
    lines = ["📱 **Avisos no celular**", ""]
    channels = cfg.channels()
    lines.append(f"- **Canais:** {', '.join(channels) if channels else 'nenhum funcionando'}")
    events = [label for key, label in EVENTS.items() if key in cfg.events]
    lines.append(f"- **O que vai:** {', '.join(events) if events else 'nada (marque em Configurações → Celular)'}")
    lines.append("- **Não perturbe:** nada vai para o celular enquanto estiver ligado.")
    hours = str(getattr(settings, "business_hours", "") or "").strip()
    lines.append(f"- **Plantão:** fora do horário de atendimento ({hours or 'sem horário'}), avisos de monitores e "
                 "da equipe só vão para quem está de plantão no dia (`/plantao`); lembretes vão sempre.")
    if cfg.mask:
        lines.append("- **Dados pessoais:** CPF, e-mail, telefone etc. saem mascarados.")
    for problem in cfg.problems():
        lines.append(f"- ⚠ {problem}")
    if cfg.enabled:
        lines += ["", "`/celular testar` manda uma mensagem de teste agora."]
    return "\n".join(lines)


def command(arg: str, settings, env=None, opener=None) -> str:
    """`/celular [testar]`."""
    if arg.strip().lower() in ("testar", "teste"):
        ok, msg = check(settings, env, opener)
        return ("✅ " if ok else "⚠ ") + msg[0].upper() + msg[1:] + "."
    return status(settings, env)


def diagnostic(settings, env=None) -> tuple[bool | None, str]:
    """Linha do /diagnostico (não envia nada)."""
    cfg = PhoneConfig.from_settings(settings, env)
    if not cfg.telegram_wanted and not cfg.whatsapp_wanted:
        return None, "não configurado (Configurações → Celular)"
    problems = cfg.problems()
    if problems:
        return False, "; ".join(problems)
    return True, f"{', '.join(cfg.channels())}; `/celular testar` envia um teste"
