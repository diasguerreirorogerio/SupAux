"""Ditado por voz no chat (botão 🎤).

A gravação (microfone, arquivo de áudio temporário) fica na interface (`gui/voice_recorder.py`);
aqui fica só a transcrição, sem Qt:

- **IA**: o áudio vai para a transcrição da OpenAI (Whisper) ou do servidor compatível
  configurado (`/audio/transcriptions`), com o modelo de `dictation_model`.
- **Local**: com o pacote opcional `faster-whisper` instalado e `dictation_local_model`
  preenchido (ex.: `small`), transcreve no próprio computador, sem internet; o áudio
  não sai da máquina. Tem preferência sobre a IA quando está disponível.
- Offline e sem transcrição local, o botão explica por que não dá para ditar.

O texto entra na caixa de mensagem para o analista conferir; nada é enviado sozinho.
"""
from __future__ import annotations

import importlib.util
import logging
from pathlib import Path

from core import llm_config

log = logging.getLogger(__name__)

LANGUAGE = "pt"
MAX_SECONDS = 2 * 60
LOCAL_PACKAGE = "faster_whisper"
LOCAL_HINT = ("Para ditar sem internet, instale o pacote opcional `faster-whisper` "
              "(`pip install faster-whisper`) e escolha o modelo em Configurações → Geral (ex.: `small`).")


class DictationError(RuntimeError):
    """Falha com mensagem pronta para o analista."""


def local_installed() -> bool:
    return importlib.util.find_spec(LOCAL_PACKAGE) is not None


def mode(settings, online: bool, local_ok=None) -> tuple[str, str]:
    """("local"|"ia"|"", explicação). "" = não dá para ditar agora; a explicação diz por quê."""
    if not getattr(settings, "dictation_enabled", True):
        return "", "O ditado por voz está desligado em Configurações → Geral."
    local_model = (getattr(settings, "dictation_local_model", "") or "").strip()
    installed = local_installed() if local_ok is None else local_ok
    if local_model and installed:
        return "local", f"Ditado local (modelo {local_model}): o áudio não sai do computador."
    if llm_config.ai_configured(settings) and online:
        where = llm_config.server_label(settings)
        return "ia", f"Ditado pela IA ({where}): o áudio é enviado para transcrição e apagado em seguida."
    if local_model and not installed:
        return "", ("O modelo local está configurado, mas o pacote `faster-whisper` não está instalado. "
                    + LOCAL_HINT)
    reason = ("a IA não está configurada (" + llm_config.missing_reason(settings) + ")"
              if not llm_config.ai_configured(settings) else "o SupAux está sem conexão com a IA")
    return "", f"Não dá para ditar agora: {reason}. " + LOCAL_HINT


def clean(text: str) -> str:
    return " ".join((text or "").split())


def _transcribe_ai(path: Path, settings, client_factory=None) -> str:
    if client_factory is None:
        from openai import OpenAI as client_factory  # noqa: N813 - dependência do langchain-openai
    kwargs = llm_config.client_kwargs(settings) or {"api_key": llm_config.api_key(settings)}
    model = (getattr(settings, "dictation_model", "") or "whisper-1").strip()
    try:
        client = client_factory(**kwargs)
        with open(path, "rb") as audio:
            result = client.audio.transcriptions.create(model=model, file=audio, language=LANGUAGE)
    except Exception as exc:  # noqa: BLE001 - erro do servidor vira mensagem
        status = getattr(exc, "status_code", None)
        if status == 404:
            raise DictationError("O servidor de IA não tem transcrição de áudio (endereço "
                                 "/audio/transcriptions) ou não conhece o modelo "
                                 f"`{model}`. " + LOCAL_HINT) from exc
        if status in (401, 403):
            raise DictationError("A IA recusou a chave ao transcrever o áudio. Confira a chave no .env.") from exc
        raise DictationError(f"Não foi possível transcrever o áudio: {exc}") from exc
    return clean(getattr(result, "text", result if isinstance(result, str) else ""))


_LOCAL_MODELS: dict = {}


def _transcribe_local(path: Path, model_name: str, model_factory=None) -> str:
    if model_factory is None:
        try:
            from faster_whisper import WhisperModel as model_factory
        except ImportError as exc:
            raise DictationError("O pacote `faster-whisper` não está instalado. " + LOCAL_HINT) from exc
    try:
        model = _LOCAL_MODELS.get((model_factory, model_name))
        if model is None:
            model = model_factory(model_name, device="cpu", compute_type="int8")
            _LOCAL_MODELS[(model_factory, model_name)] = model
        segments, _info = model.transcribe(str(path), language=LANGUAGE)
        return clean(" ".join(seg.text for seg in segments))
    except DictationError:
        raise
    except Exception as exc:  # noqa: BLE001 - modelo ausente, áudio inválido...
        raise DictationError(f"A transcrição local falhou: {exc}") from exc


def transcribe(path: Path, settings, online: bool = True, client_factory=None,
               model_factory=None, local_ok=None) -> str:
    """Texto do áudio. Levanta DictationError com a explicação quando não dá."""
    chosen, why = mode(settings, online, local_ok=local_ok)
    if not chosen:
        raise DictationError(why)
    if chosen == "local":
        text = _transcribe_local(Path(path), settings.dictation_local_model.strip(), model_factory)
    else:
        text = _transcribe_ai(Path(path), settings, client_factory)
    if not text:
        raise DictationError("Não entendi nada no áudio. Fale mais perto do microfone e tente de novo.")
    return text


def check(settings) -> tuple[bool, str]:
    """Botão "Testar ditado" das Configurações: diz qual caminho será usado (sem gravar)."""
    chosen, why = mode(settings, online=True)
    return bool(chosen), why
