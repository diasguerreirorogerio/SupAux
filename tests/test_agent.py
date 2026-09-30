import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

import core.agent as agent_mod
from core.config import AppSettings
from tests.conftest import openai_quota_error

SETTINGS = AppSettings(smtp_host="smtp.empresa.com", smtp_from="bot@empresa.com",
                       email_allowed_domains="empresa.com")


class ScriptedLLM(GenericFakeChatModel):
    """LLM falso que segue um roteiro de mensagens (inclusive chamadas de tools)."""

    def bind_tools(self, tools, **kwargs):
        return self


def test_offline_mode_without_key(workdir, no_openai_key):
    agent = agent_mod.build_agent(SETTINGS)
    notice = agent.warmup()
    assert "Modo offline" in notice
    text, online = agent.status()
    assert not online and "sem chave" in text
    reply = agent.invoke("erro 1045 conta bloqueada")
    assert "manual_login.md" in reply


def test_commands_work_offline(workdir, no_openai_key):
    agent = agent_mod.build_agent(SETTINGS)
    agent.warmup()
    assert "Comandos disponíveis" in agent.invoke("/ajuda")
    assert "bloqueada" in agent.invoke("/sql DELETE FROM usuarios")
    assert "Base de conhecimento" in agent.invoke("/status")
    assert "reindexada" in agent.invoke("/reindexar")
    assert "desconhecido" in agent.invoke("/foo")
    assert "domínio não permitido" in agent.invoke("/email x@evil.com | a | b")


def test_email_command_asks_confirmation(workdir, no_openai_key):
    agent = agent_mod.build_agent(SETTINGS)
    asked = []
    agent.confirm_email = lambda d: asked.append(d) or False
    assert "cancelado" in agent.invoke("/enviar-log chefe@empresa.com")
    assert asked[0].attachment_text and "enviar-log" in asked[0].attachment_text


def test_progress_is_reported(workdir, no_openai_key):
    agent = agent_mod.build_agent(SETTINGS)
    steps = []
    agent.on_progress = steps.append
    agent.invoke("/reindexar")
    assert steps == ["Reindexando a base de conhecimento"]


def test_llm_uses_tools_and_keeps_memory(workdir, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    script = iter([
        AIMessage("", tool_calls=[{"name": "buscar_base_conhecimento",
                                   "args": {"consulta": "erro 1045"}, "id": "c1"}]),
        AIMessage("A conta está bloqueada (fonte: manual_login.md)."),
        AIMessage("Segunda resposta."),
    ])
    import langchain_openai
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: ScriptedLLM(messages=script))

    agent = agent_mod.build_agent(SETTINGS)
    steps = []
    agent.on_progress = steps.append
    assert agent.status()[1] is True
    assert "bloqueada" in agent.invoke("não consigo logar")
    assert "Pesquisando na base de conhecimento" in steps
    assert agent.invoke("e agora?") == "Segunda resposta."


def test_no_credit_falls_back_offline_and_suspends_llm(workdir, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    agent = agent_mod.build_agent(SETTINGS)

    calls = []

    class Broke:
        def invoke(self, *a, **k):
            calls.append(1)
            raise openai_quota_error()

    agent._graph = Broke()
    reply = agent.invoke("nota fiscal 539")
    assert "sem créditos" in reply and "notas_versao.txt" in reply
    assert agent.status() == ("Modo offline · conta OpenAI sem créditos", False)

    agent.invoke("outra pergunta")
    assert len(calls) == 1  # não insiste enquanto está suspenso

    assert "tentará" in agent.invoke("/online")
    agent.invoke("mais uma")
    assert len(calls) == 2


@pytest.mark.parametrize("model, has_temperature", [("gpt-4.1-mini", True), ("gpt-5-mini", False),
                                                    ("o4-mini", False)])
def test_temperature_only_for_models_that_accept_it(workdir, monkeypatch, model, has_temperature):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    captured = {}
    import langchain_openai
    monkeypatch.setattr(langchain_openai, "ChatOpenAI",
                        lambda **kw: captured.update(kw) or ScriptedLLM(messages=iter([])))
    agent_mod.build_agent(AppSettings(llm_model=model))
    assert ("temperature" in captured) is has_temperature
