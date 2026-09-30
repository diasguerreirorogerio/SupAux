"""LLM falso que segue um roteiro e faz streaming como a OpenAI.

Cada item do roteiro é um AIMessage: o texto sai em pedaços (palavra a palavra),
as tool_calls saem no último pedaço, com usage_metadata — o que permite testar
streaming, chamadas de ferramentas e contagem de tokens sem rede.
"""
from __future__ import annotations

import re
from typing import Any, Iterator

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult


DEFAULT_USAGE = {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}


class ScriptedChatModel(BaseChatModel):
    script: list[AIMessage]
    calls: int = 0
    seen: list[list[BaseMessage]] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _next(self, messages: list[BaseMessage]) -> AIMessage:
        self.seen.append(list(messages))
        msg = self.script[self.calls]
        self.calls += 1
        return msg

    def _generate(self, messages, stop=None, run_manager=None, **kwargs: Any) -> ChatResult:
        msg = self._next(messages)
        if not msg.usage_metadata:  # como no streaming: a OpenAI sempre informa o uso
            msg = msg.model_copy(update={"usage_metadata": DEFAULT_USAGE})
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def _stream(self, messages, stop=None, run_manager=None,
                **kwargs: Any) -> Iterator[ChatGenerationChunk]:
        msg = self._next(messages)
        pieces = re.findall(r"\S+\s*", msg.content) if isinstance(msg.content, str) else []
        for piece in pieces:
            chunk = ChatGenerationChunk(message=AIMessageChunk(content=piece))
            if run_manager:
                run_manager.on_llm_new_token(piece, chunk=chunk)
            yield chunk
        yield ChatGenerationChunk(message=AIMessageChunk(
            content="",
            tool_call_chunks=[
                {"name": tc["name"], "args": __import__("json").dumps(tc["args"]),
                 "id": tc["id"], "index": i}
                for i, tc in enumerate(msg.tool_calls)
            ],
            usage_metadata=msg.usage_metadata or DEFAULT_USAGE,
        ))
