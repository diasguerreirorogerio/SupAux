"""Perguntas pelo Telegram: o bot do `/celular` responde perguntas usando a base de conhecimento.

Ligue em Configurações → Celular → "Responder perguntas pelo Telegram". Usa o mesmo bot dos avisos
(token em SUPAUX_TELEGRAM_TOKEN no `.env`). O SupAux precisa estar aberto no computador: ele confere
as mensagens novas de minuto em minuto (quando o chat não está ocupado) e responde.

Segurança:
- Só responde a conversas autorizadas: os ids em "Chats autorizados" (vazio = só o id dos avisos,
  em "Telegram (id da conversa)"). Para qualquer outro, diz uma vez que não está autorizado e
  mostra o id, para quem quiser liberar nas Configurações.
- Por aqui o SupAux só procura na base de conhecimento. Nenhum comando roda pelo Telegram
  (nada de `/sql`, `/nota`, `/lembrar`...), a IA não recebe as ferramentas de banco, notas ou
  conversas, e nenhuma conversa de atendimento é lida para responder.
- Com "mascarar dados pessoais" ligado, a pergunta vai mascarada para a IA e a resposta sai
  mascarada para o Telegram.

    /telegram       mostra se está ligado, quem pode perguntar e quantas perguntas foram respondidas

O ponto de leitura das mensagens fica em `data/telegram_perguntas.json` (neste computador).
"""
from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from core.phone_alerts import TELEGRAM_TOKEN_ENV
from core.privacy import mask_sensitive

log = logging.getLogger(__name__)

STATE_FILE = Path("data/telegram_perguntas.json")
TIMEOUT_S = 15
MAX_QUESTION = 1000
MAX_REPLY = 3500  # o Telegram aceita até 4096 caracteres por mensagem
FRESH_S = 10 * 60  # na primeira vez, mensagens mais velhas que isso não são respondidas
MAX_PER_ROUND = 5
HELP = ("Olá! Sou o SupAux. Mande uma pergunta em texto e eu respondo usando a base de conhecimento "
        "da equipe (ex.: \"como resolver rejeição 539 na NF-e?\"). Comandos do SupAux não funcionam "
        "por aqui: para consultas e anotações, use o SupAux no computador.")
NO_COMMANDS = ("Por aqui eu só respondo perguntas sobre a base de conhecimento. Comandos do SupAux "
               "(como /sql, /nota ou /lembrar) só funcionam no computador. Mande a pergunta em texto.")
TEXT_ONLY = "Por enquanto só entendo perguntas em texto. Escreva a pergunta, por favor."


def allowed_chats(settings) -> set[str]:
    raw = str(getattr(settings, "telegram_allowed_chats", "") or "")
    chats = {c for c in re.split(r"[\s,;]+", raw) if re.fullmatch(r"-?\d{3,20}", c)}
    if not chats:
        own = str(getattr(settings, "phone_telegram_chat", "") or "").strip()
        if re.fullmatch(r"-?\d{3,20}", own):
            chats.add(own)
    return chats


def enabled(settings) -> bool:
    return bool(getattr(settings, "telegram_questions", False))


def store_down_enabled(settings) -> bool:
    """Abrir atendimento com o aviso do RGConnect encaminhado ao bot (Configurações → Celular)."""
    return bool(getattr(settings, "telegram_store_down", False))


ONLY_ALERTS = ("Por aqui eu só recebo os avisos do RGConnect encaminhados (máquina ou rede offline), para abrir o "
               "atendimento no SupAux. As perguntas pelo Telegram estão desligadas.")


def _plain(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", str(text or ""))
    text = text.replace("**", "").replace("`", "")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text if len(text) <= MAX_REPLY else text[:MAX_REPLY - 1].rstrip() + "…"


@dataclass
class State:
    path: Path = STATE_FILE
    offset: int = 0
    answered: int = 0
    refused: set[str] = field(default_factory=set)  # chats já avisados de que não estão autorizados (nesta sessão)
    loaded: bool = field(default=False, repr=False)

    def load(self) -> "State":
        if self.loaded:
            return self
        self.loaded = True
        try:
            data = json.loads(Path(self.path).read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self.offset = int(data.get("offset", 0) or 0)
                self.answered = int(data.get("respondidas", 0) or 0)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError):
            log.warning("Arquivo das perguntas pelo Telegram ilegível; começando de novo", exc_info=True)
        return self

    def save(self) -> None:
        try:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            Path(self.path).write_text(json.dumps({"offset": self.offset, "respondidas": self.answered},
                                                  indent=2), encoding="utf-8")
        except OSError:
            log.warning("Não consegui gravar o ponto de leitura do Telegram", exc_info=True)


class Bot:
    """Fala com a API do Telegram (getUpdates / sendMessage). `opener` troca a rede nos testes."""

    def __init__(self, token: str, opener=None) -> None:
        self.token = token
        self.opener = opener or urllib.request.urlopen

    def _call(self, method: str, payload: dict) -> dict:
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{self.token}/{method}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "SupAux"}, method="POST")
        with self.opener(request, timeout=TIMEOUT_S) as response:
            data = json.loads(response.read(1024 * 1024).decode("utf-8") or "{}")
        if not data.get("ok", False):
            raise ValueError(str(data.get("description", "o Telegram recusou")))
        return data

    def updates(self, offset: int) -> list[dict]:
        payload = {"timeout": 0, "allowed_updates": ["message"], "limit": 20}
        if offset:
            payload["offset"] = offset
        return list(self._call("getUpdates", payload).get("result", []))

    def reply(self, chat: str, text: str, to_message: int | None = None) -> None:
        payload = {"chat_id": chat, "text": text, "disable_web_page_preview": True}
        if to_message:
            payload["reply_parameters"] = {"message_id": to_message, "allow_sending_without_reply": True}
        self._call("sendMessage", payload)

    def scrub(self, text: str) -> str:
        text = str(text)
        return text.replace(self.token, "***") if self.token else text


AnswerFn = Callable[[str], str]


def poll(state: State, settings, answer: AnswerFn, env=None, opener=None, now: float | None = None,
         on_alert: AnswerFn | None = None) -> str:
    """Lê as mensagens novas e responde as autorizadas. Devolve '' ou o problema (para o log/status).
    Nunca lança: o Telegram fora do ar não pode atrapalhar o SupAux.

    `on_alert(texto)`: com "abrir atendimento com avisos do RGConnect" ligado, recebe o aviso de
    offline encaminhado e devolve a resposta do bot (o atendimento é aberto no computador)."""
    alerts_on = store_down_enabled(settings) and on_alert is not None
    if not enabled(settings) and not alerts_on:
        return ""
    import os

    env = os.environ if env is None else env
    token = str(env.get(TELEGRAM_TOKEN_ENV, "") or "").strip()
    if not token:
        return f"falta o token do bot em {TELEGRAM_TOKEN_ENV} no .env"
    state.load()
    bot = Bot(token, opener)
    now = time.time() if now is None else now
    first_time = state.offset == 0
    try:
        updates = bot.updates(state.offset)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        problem = bot.scrub(getattr(exc, "reason", exc))
        log.warning("Telegram (perguntas): %s", problem)
        return f"não foi possível ler o Telegram: {problem}"
    allowed = allowed_chats(settings)
    mask = bool(getattr(settings, "mask_personal_data", True))
    handled = 0
    for update in updates:
        if handled >= MAX_PER_ROUND:
            break  # o resto fica para a próxima rodada
        state.offset = max(state.offset, int(update.get("update_id", 0)) + 1)
        message = update.get("message") or {}
        chat = str((message.get("chat") or {}).get("id", ""))
        if not chat:
            continue
        if first_time and now - float(message.get("date", now)) > FRESH_S:
            continue  # acabou de ligar: não responde o que ficou parado no bot
        reply = _reply_for(message, chat, allowed, state, answer if enabled(settings) else None,
                           on_alert if alerts_on else None)
        if reply is None:
            continue
        handled += 1
        try:
            bot.reply(chat, _plain(mask_sensitive(reply) if mask else reply), message.get("message_id"))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            log.warning("Telegram (perguntas): resposta não enviada: %s", bot.scrub(getattr(exc, "reason", exc)))
    state.save()
    return ""


def _reply_for(message: dict, chat: str, allowed: set[str], state: State, answer: AnswerFn | None,
               on_alert: AnswerFn | None = None) -> str | None:
    if chat not in allowed:
        if chat in state.refused:
            return None
        state.refused.add(chat)
        log.info("Telegram (perguntas): conversa %s não autorizada", chat)
        return (f"Esta conversa não está autorizada a perguntar ao SupAux. Se for sua, coloque o id {chat} "
                "em Configurações → Celular → Chats autorizados.")
    text = str(message.get("text") or "").strip()
    if not text:
        return TEXT_ONLY
    if text.startswith("/"):
        command = text.split()[0].split("@")[0].lower()
        if answer is None:
            return ONLY_ALERTS
        return HELP if command in ("/start", "/ajuda", "/help") else NO_COMMANDS
    if on_alert is not None:
        from core import store_down

        if store_down.parse(text[:MAX_QUESTION]) is not None:
            try:
                return on_alert(text[:MAX_QUESTION])
            except Exception:  # noqa: BLE001 - um aviso que falha não pode travar as outras mensagens
                log.warning("Telegram: falha ao abrir o atendimento do aviso do RGConnect", exc_info=True)
                return "Não consegui abrir o atendimento agora. Cole o aviso no chat do SupAux."
    if answer is None:
        return ONLY_ALERTS
    try:
        reply = answer(text[:MAX_QUESTION])
    except Exception:  # noqa: BLE001 - uma pergunta que falha não pode travar as outras
        log.warning("Telegram (perguntas): falha ao responder", exc_info=True)
        return "Não consegui responder agora. Tente de novo em alguns minutos."
    state.answered += 1
    return reply


def status(state: State, settings, env=None) -> str:
    import os

    env = os.environ if env is None else env
    state.load()
    if store_down_enabled(settings):
        alerts_line = ("- Avisos do RGConnect encaminhados ao bot (máquina ou rede offline) abrem um atendimento "
                       "no computador, com o cliente das notas.")
    else:
        alerts_line = ""
    if not enabled(settings):
        if alerts_line:
            return ("📱 **Telegram**: as perguntas estão desligadas, mas o bot recebe os avisos do RGConnect "
                    "encaminhados das conversas autorizadas (" + ", ".join(sorted(allowed_chats(settings))) + ").\n"
                    + alerts_line)
        return ("As perguntas pelo Telegram estão **desligadas**. Ligue em Configurações → Celular → "
                "\"Responder perguntas pelo Telegram\": o bot dos avisos passa a responder perguntas usando a "
                "base de conhecimento (só a base: nenhum comando roda por lá).")
    chats = allowed_chats(settings)
    lines = ["📱 **Perguntas pelo Telegram**: ligadas. O SupAux precisa estar aberto neste computador."]
    if not str(env.get(TELEGRAM_TOKEN_ENV, "") or "").strip():
        lines.append(f"- ⚠ Falta o token do bot em `{TELEGRAM_TOKEN_ENV}` no `.env`.")
    lines.append(f"- Quem pode perguntar: {', '.join(sorted(chats))}" if chats else
                 "- ⚠ Nenhuma conversa autorizada: preencha Configurações → Celular → Chats autorizados.")
    lines.append(f"- Perguntas respondidas: {state.answered}")
    lines.append("- Por lá só a base de conhecimento responde: nenhum comando roda e nenhuma conversa é lida.")
    if alerts_line:
        lines.append(alerts_line)
    return "\n".join(lines)
