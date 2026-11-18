import pytest
from langchain_core.messages import AIMessage

import core.agent as agent_mod
from core.config import AppSettings
from tests.conftest import openai_quota_error
from tests.fake_llm import ScriptedChatModel

SETTINGS = AppSettings(smtp_host="smtp.empresa.com", smtp_from="bot@empresa.com",
                       email_allowed_domains="empresa.com")


def use_script(monkeypatch, *messages: AIMessage) -> ScriptedChatModel:
    """Substitui o ChatOpenAI por um modelo roteirizado (com streaming) e liga a 'chave'."""
    import langchain_openai

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    model = ScriptedChatModel(script=list(messages))
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: model)
    return model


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
    model = use_script(
        monkeypatch,
        AIMessage("", tool_calls=[{"name": "buscar_base_conhecimento",
                                   "args": {"consulta": "erro 1045"}, "id": "c1"}]),
        AIMessage("A conta está bloqueada (fonte: manual_login.md)."),
        AIMessage("Segunda resposta."),
    )
    agent = agent_mod.build_agent(SETTINGS)
    steps = []
    agent.on_progress = steps.append
    assert agent.status()[1] is True
    assert "bloqueada" in agent.invoke("não consigo logar")
    assert "Pesquisando na base de conhecimento" in steps
    # o resultado da tool chegou ao modelo
    assert any(m.type == "tool" and "manual_login.md" in m.content for m in model.seen[1])
    assert agent.invoke("e agora?") == "Segunda resposta."
    # memória: a 2ª pergunta leva o histórico da 1ª
    assert any(m.type == "human" and m.content == "não consigo logar" for m in model.seen[2])


def test_streaming_sends_partial_text_and_restarts_after_tool_call(workdir, monkeypatch):
    use_script(
        monkeypatch,
        AIMessage("Vou consultar a base.", tool_calls=[{
            "name": "buscar_base_conhecimento", "args": {"consulta": "539"}, "id": "c1"}]),
        AIMessage("A nota foi rejeitada por duplicidade."),
    )
    agent = agent_mod.build_agent(SETTINGS)
    partials = []
    agent.on_token = partials.append
    final = agent.invoke("nota 539?")
    assert final == "A nota foi rejeitada por duplicidade."
    assert partials[0] == "Vou "                    # começa a aparecer antes de terminar
    assert "Vou consultar a base." in partials       # preâmbulo do 1º passo...
    assert partials[-1] == final                     # ...substituído pela resposta final
    assert "A " in partials                          # o 2º passo recomeça do zero


def test_token_usage_is_counted_per_session_and_month(workdir, monkeypatch):
    usage = {"input_tokens": 1000, "output_tokens": 50, "total_tokens": 1050}
    use_script(monkeypatch, AIMessage("ok", usage_metadata=usage),
               AIMessage("ok 2", usage_metadata=usage))
    agent = agent_mod.build_agent(SETTINGS)
    agent.invoke("a")
    agent.invoke("b")
    assert (agent.usage.session.input_tokens, agent.usage.session.requests) == (2000, 2)
    assert agent.usage.month().output_tokens == 100
    assert "2.000 de entrada" in agent.invoke("/status")
    # o acumulado do mês sobrevive a um novo agente (arquivo data/usage.json)
    assert agent_mod.build_agent(SETTINGS).usage.month().requests == 2


def test_conversation_history_is_saved_per_conversation(workdir, no_openai_key):
    agent = agent_mod.build_agent(SETTINGS)
    agent.invoke("/ajuda")
    files = list((workdir / "data" / "conversas").glob("*.md"))
    assert len(files) == 1
    text = files[0].read_text(encoding="utf-8")
    assert "### Usuário" in text and "/ajuda" in text and "Comandos disponíveis" in text


def test_history_can_be_disabled(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent.invoke("/ajuda")
    assert not (workdir / "data" / "conversas").exists()


def test_no_credit_falls_back_offline_and_suspends_llm(workdir, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    agent = agent_mod.build_agent(SETTINGS)

    calls = []

    class Broke:
        def stream(self, *a, **k):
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


@pytest.mark.parametrize("mask", [True, False])
def test_personal_data_is_masked_before_reaching_the_llm(workdir, monkeypatch, mask):
    (workdir / "data/knowledge_base/cliente.txt").write_text(
        "Cliente Maria, CPF 529.982.247-25, e-mail maria@cliente.com, relatou erro 7788.",
        encoding="utf-8")
    model = use_script(
        monkeypatch,
        AIMessage("", tool_calls=[{"name": "buscar_base_conhecimento",
                                   "args": {"consulta": "erro 7788"}, "id": "c1"}]),
        AIMessage("ok"),
    )
    agent_mod.build_agent(AppSettings(mask_personal_data=mask)).invoke("erro 7788?")
    tool_output = next(m.content for m in model.seen[1] if m.type == "tool")
    assert "erro 7788" in tool_output
    assert ("529.982.247-25" in tool_output) is not mask
    assert ("maria@cliente.com" in tool_output) is not mask


def test_stop_button_interrupts_streaming_and_conversation_continues(workdir, monkeypatch):
    use_script(monkeypatch,
               AIMessage("uma resposta bem longa que o usuário vai interromper no meio"),
               AIMessage("próxima resposta normal"))
    agent = agent_mod.build_agent(SETTINGS)
    seen = []

    def on_token(text):
        seen.append(text)
        if len(seen) == 3:
            agent.cancel()  # como o botão Parar, chamado durante o streaming

    agent.on_token = on_token
    reply = agent.invoke("pergunta")
    assert reply.startswith(seen[-1]) and "Resposta interrompida" in reply
    assert len(seen) == 3  # parou logo após o pedido
    assert agent.invoke("outra pergunta") == "próxima resposta normal"


def test_saved_query_commands(workdir, no_openai_key):
    (workdir / "data/consultas").mkdir(parents=True)
    (workdir / "data/consultas/usuario.sql").write_text(
        "-- Situação de um usuário\nSELECT * FROM usuarios WHERE login = :login", encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings(pg_host="127.0.0.1", pg_port=1))
    assert "`usuario`" in agent.invoke("/consultas") and "login=…" in agent.invoke("/consultas")
    assert "precisa de: `login`" in agent.invoke("/rodar usuario") and "login=…" in agent.invoke("/rodar usuario")
    assert "não encontrada" in agent.invoke("/rodar outra")
    assert "Uso:" in agent.invoke("/rodar")
    assert "Banco indisponível" in agent.invoke("/rodar usuario login=maria")


def test_connection_drop_in_the_middle_of_streaming_falls_back_offline(workdir, monkeypatch):
    import httpx
    import openai
    from langchain_core.messages import AIMessageChunk

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    agent = agent_mod.build_agent(SETTINGS)

    class DropsMidway:
        def stream(self, *a, **k):
            yield "messages", (AIMessageChunk(content="Começando a "), {
                "langgraph_node": "model", "langgraph_step": 1})
            raise openai.APIConnectionError(request=httpx.Request("POST", "https://x"))

    agent._graph = DropsMidway()
    partials = []
    agent.on_token = partials.append
    reply = agent.invoke("nota fiscal 539")
    assert partials == ["Começando a "]
    assert "sem conexão" in reply and "notas_versao.txt" in reply  # resposta offline completa


@pytest.mark.parametrize("model, has_temperature", [("gpt-4.1-mini", True), ("gpt-5-mini", False),
                                                    ("o4-mini", False)])
def test_temperature_only_for_models_that_accept_it(workdir, monkeypatch, model, has_temperature):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    captured = {}
    import langchain_openai
    monkeypatch.setattr(langchain_openai, "ChatOpenAI",
                        lambda **kw: captured.update(kw) or ScriptedChatModel(script=[]))
    agent_mod.build_agent(AppSettings(llm_model=model))
    assert ("temperature" in captured) is has_temperature
    assert captured["stream_usage"] is True  # necessário para contar tokens no streaming
