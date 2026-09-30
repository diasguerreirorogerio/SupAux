"""Lógica do agente (LLM + ferramentas).

O agente usa a OpenAI via LangChain (`create_agent`, construído sobre LangGraph)
com memória da conversa em processo. As tools (RAG, PostgreSQL read-only e
e-mail) são registradas em `_load_tools` conforme forem implementadas.

Sem OPENAI_API_KEY configurada, cai no `EchoAgent` para a GUI continuar testável.
"""
from __future__ import annotations

import logging
import os
import time
import uuid
from typing import Protocol

from core.config import AppSettings

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """\
Você é o SupAux, um agente de suporte técnico que atende analistas de suporte.
Responda sempre em português do Brasil, de forma objetiva e técnica, usando
Markdown (listas, `código`, blocos ```sql```) quando ajudar a leitura.

Regras:
- Baseie-se na documentação e nos dados obtidos pelas ferramentas; se não
  souber ou não encontrar a informação, diga isso claramente em vez de inventar.
- Nunca sugira executar comandos que alterem dados em produção sem alertar
  explicitamente sobre o risco.
- Ao propor diagnósticos, liste hipóteses em ordem de probabilidade e os
  próximos passos para confirmá-las.
"""

# Modelos de raciocínio da OpenAI não aceitam `temperature` diferente do padrão
_NO_TEMPERATURE_PREFIXES = ("o1", "o3", "o4", "gpt-5")


class SupportAgent(Protocol):
    """Contrato consumido pela GUI. Chamado SEMPRE fora da thread da interface."""

    def invoke(self, message: str) -> str: ...

    def reset(self) -> None: ...


class LLMAgent:
    """Agente OpenAI com memória por conversa (thread_id)."""

    def __init__(self, settings: AppSettings) -> None:
        from langchain.agents import create_agent
        from langchain_openai import ChatOpenAI
        from langgraph.checkpoint.memory import InMemorySaver

        model_kwargs: dict = {"model": settings.llm_model, "timeout": 60, "max_retries": 2}
        if not settings.llm_model.startswith(_NO_TEMPERATURE_PREFIXES):
            model_kwargs["temperature"] = settings.llm_temperature
        llm = ChatOpenAI(**model_kwargs)

        self._graph = create_agent(
            llm,
            tools=_load_tools(settings),
            system_prompt=SYSTEM_PROMPT,
            checkpointer=InMemorySaver(),
        )
        self._thread_id = uuid.uuid4().hex
        log.info("Agente OpenAI pronto (modelo: %s)", settings.llm_model)

    def invoke(self, message: str) -> str:
        result = self._graph.invoke(
            {"messages": [{"role": "user", "content": message}]},
            config={"configurable": {"thread_id": self._thread_id}},
        )
        return _message_text(result["messages"][-1])

    def reset(self) -> None:
        # Nova thread = histórico limpo; o anterior fica só na memória do processo
        self._thread_id = uuid.uuid4().hex


class EchoAgent:
    """Backend de teste: simula latência de um LLM e devolve Markdown."""

    def __init__(self, delay_s: float = 1.2, notice: str | None = None) -> None:
        self.delay_s = delay_s
        self.notice = notice
        self._turns = 0

    def invoke(self, message: str) -> str:
        time.sleep(self.delay_s)  # Simula a chamada de rede ao LLM
        if message.strip().lower() == "/erro":
            raise RuntimeError("Falha simulada no backend (comando /erro).")
        self._turns += 1
        reply = f"**Recebido** (turno {self._turns}):\n\n> {message}\n\n"
        if self.notice:
            reply += f"⚠ {self.notice}"
        return reply

    def reset(self) -> None:
        self._turns = 0


def _load_tools(settings: AppSettings) -> list:
    """Registro das tools do agente (RAG, banco read-only, e-mail) — próximas etapas."""
    return []


def _message_text(message) -> str:
    """Extrai o texto de um AIMessage (conteúdo pode ser str ou lista de blocos)."""
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(
        block.get("text", "") if isinstance(block, dict) else str(block) for block in content
    )


def build_agent(settings: AppSettings | None = None) -> SupportAgent:
    settings = settings or AppSettings.load()
    if not os.environ.get("OPENAI_API_KEY"):
        log.warning("OPENAI_API_KEY não definida; usando backend de teste.")
        return EchoAgent(
            notice="OPENAI_API_KEY não configurada. Crie o arquivo `.env` a partir do "
            "`.env.example`, preencha a chave e reinicie o SupAux."
        )
    try:
        return LLMAgent(settings)
    except Exception as exc:  # noqa: BLE001 - a GUI deve abrir mesmo com erro de config
        log.exception("Falha ao inicializar o agente")
        return EchoAgent(notice=f"Falha ao inicializar o agente OpenAI: {exc}")
