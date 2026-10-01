"""Chamados: autenticação Basic, exemplos prontos e IA abrindo chamado; idiomas no /para-cliente."""
import json
from pathlib import Path

from langchain_core.messages import AIMessage

import core.agent as agent_mod
from core import problem_report, tickets
from core.config import AppSettings
from tests.fake_llm import ScriptedChatModel
from tests.conftest import TicketServer

ROOT = Path(__file__).resolve().parents[1]


def use_script(monkeypatch, *messages):
    import langchain_openai

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    model = ScriptedChatModel(script=list(messages))
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: model)
    return model


# ------------------------------ autenticação --------------------------------- #
def test_ticket_auth_header_wins(ticket_server, monkeypatch):
    monkeypatch.setenv("TICKET_TOKEN", "tok")
    monkeypatch.setenv("TICKET_AUTH", " Basic dm9jZTp0b2tlbg== ")
    ok, _ = tickets.send(tickets.TicketDraft("t", "d", "", ticket_server))
    assert ok and TicketServer.received[0][2]["Authorization"] == "Basic dm9jZTp0b2tlbg=="


def test_problem_report_scrubs_ticket_auth(monkeypatch):
    monkeypatch.setenv("TICKET_AUTH", "Basic segredoJira123")
    assert "segredoJira123" not in problem_report.scrub("header Basic segredoJira123")


# --------------------------- exemplos de modelo ------------------------------ #
def test_shipped_examples_are_valid_templates():
    folder = ROOT / "data" / "exemplos_chamado"
    draft = tickets.TicketDraft('Erro "x"', "linha 1\nlinha 2", "Padaria", "http://x")
    for name in ("jira.json", "integrador.json"):
        body = json.loads(tickets.build_payload(draft, (folder / name).read_text(encoding="utf-8")))
        assert body, name
    jira = json.loads(tickets.build_payload(draft, (folder / "jira.json").read_text(encoding="utf-8")))
    assert jira["fields"]["summary"] == 'Erro "x"'
    assert jira["fields"]["description"].startswith("linha 1\nlinha 2\n\nCliente: Padaria")
    assert "TICKET_AUTH" in (folder / "LEIA-ME.txt").read_text(encoding="utf-8")


def test_jira_example_end_to_end(workdir, no_openai_key, ticket_server, monkeypatch):
    TicketServer.reply = b'{"id": "10042", "key": "SUP-17", "self": "https://x"}'
    (workdir / "data" / "chamado_modelo.json").write_text(
        (ROOT / "data" / "exemplos_chamado" / "jira.json").read_text(encoding="utf-8"),
        encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings(save_history=False, ticket_webhook_url=ticket_server))
    agent.invoke("cliente sem acesso ao portal")
    agent.confirm_ticket = lambda d: True
    reply = agent.invoke("/chamado Portal fora")
    assert reply == "✅ Chamado **10042** aberto: Portal fora"  # "id" vem antes de "key"
    assert TicketServer.received[0][1]["fields"]["project"] == {"key": "SUP"}


def test_env_example_documents_ticket_auth():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "TICKET_TOKEN" in text and "TICKET_AUTH" in text


# ----------------------------- IA abre chamado -------------------------------- #
def test_llm_opens_ticket_with_confirmation(workdir, monkeypatch, ticket_server):
    use_script(monkeypatch,
               AIMessage("", tool_calls=[{"name": "abrir_chamado", "id": "c1",
                                          "args": {"titulo": "VPN caiu na filial"}}]),
               AIMessage("Chamado aberto."))
    monkeypatch.setattr(agent_mod.HybridAgent, "_summarize", lambda self: "Resumo do caso.")
    agent = agent_mod.build_agent(AppSettings(save_history=False, ticket_webhook_url=ticket_server))
    asked = []
    agent.confirm_ticket = lambda d: asked.append(d.title) or True
    agent.transcript.append(("01/10/2026 10:00:00", "Usuário", "a VPN da filial caiu"))
    assert agent.invoke("abre um chamado disso, por favor") == "Chamado aberto."
    assert asked == ["VPN caiu na filial"]
    assert TicketServer.received[0][1]["titulo"] == "VPN caiu na filial"


def test_llm_ticket_cancelled(workdir, monkeypatch, ticket_server):
    model = use_script(monkeypatch,
                       AIMessage("", tool_calls=[{"name": "abrir_chamado", "id": "c1",
                                                  "args": {}}]),
                       AIMessage("Tudo bem, não abri."))
    monkeypatch.setattr(agent_mod.HybridAgent, "_summarize", lambda self: "Resumo.")
    agent = agent_mod.build_agent(AppSettings(save_history=False, ticket_webhook_url=ticket_server))
    agent.confirm_ticket = lambda d: False
    agent.transcript.append(("01/10/2026 10:00:00", "Usuário", "erro x"))
    agent.invoke("abre chamado")
    assert "cancelada" in model.seen[1][-1].content and TicketServer.received == []


# ------------------------------ idiomas --------------------------------------- #
def test_rewrite_in_english(workdir, monkeypatch):
    model = use_script(monkeypatch, AIMessage("Hello! Your access is restored."))
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    reply = agent.invoke("/para-cliente en conta desbloqueada")
    assert "Your access is restored" in reply
    system, human = model.seen[0]
    assert "escreva a mensagem final em inglês" in system.content
    assert human.content == "conta desbloqueada"


def test_rewrite_language_word_alone_is_text(workdir, monkeypatch):
    model = use_script(monkeypatch, AIMessage("ok"))
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent.invoke("/para-cliente es")  # só "es": é o texto, não o idioma
    system, human = model.seen[0]
    assert "IMPORTANTE" not in system.content and human.content == "es"
    agent.invoke("/para-cliente espanhol cuenta bloqueada")
    assert "em espanhol" in model.seen[1][0].content
