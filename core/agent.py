"""Lógica do agente (LLM + ferramentas).

FASE 1 (atual): apenas um backend *fake* para validar a interface gráfica.
FASE 2: substituir `EchoAgent` por um agente LangGraph com as tools de RAG,
banco de dados (read-only) e e-mail, mantendo a mesma interface `SupportAgent`.
"""
from __future__ import annotations

import time
from typing import Protocol


class SupportAgent(Protocol):
    """Contrato consumido pela GUI. Chamado SEMPRE fora da thread da interface."""

    def invoke(self, message: str) -> str: ...

    def reset(self) -> None: ...


class EchoAgent:
    """Backend de teste: simula latência de um LLM e devolve Markdown."""

    def __init__(self, delay_s: float = 1.2) -> None:
        self.delay_s = delay_s
        self._turns = 0

    def invoke(self, message: str) -> str:
        time.sleep(self.delay_s)  # Simula a chamada de rede ao LLM
        if message.strip().lower() == "/erro":
            raise RuntimeError("Falha simulada no backend (comando /erro).")
        self._turns += 1
        return (
            f"**Recebido** (turno {self._turns}):\n\n"
            f"> {message}\n\n"
            "Este é um *backend de teste*. Na próxima fase vou:\n"
            "- consultar a base de conhecimento (RAG);\n"
            "- executar `SELECT` read-only no PostgreSQL;\n"
            "- enviar e-mails técnicos."
        )

    def reset(self) -> None:
        self._turns = 0


def build_agent() -> SupportAgent:
    return EchoAgent()
