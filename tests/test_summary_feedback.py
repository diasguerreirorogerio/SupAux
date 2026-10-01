from langchain_core.messages import AIMessage

import core.agent as agent_mod
from core import feedback
from core.config import AppSettings
from core.summary import offline_summary, relevant_entries, transcript_for_llm
from tests.conftest import openai_quota_error
from tests.fake_llm import ScriptedChatModel

ENTRIES = [
    ("10:00", "Usuário", "erro 1045 ao logar"),
    ("10:00", "SupAux", "Verifique o campo bloqueado_ate."),
    ("10:01", "Usuário", "/sql SELECT 1"),
    ("10:01", "SupAux", "| ?column? |"),
    ("10:02", "Usuário", "/resumo"),
    ("10:02", "SupAux", "resumo anterior"),
]


def test_summary_ignores_its_own_requests():
    kept = relevant_entries(ENTRIES)
    assert [e[2] for e in kept] == [e[2] for e in ENTRIES[:4]]


def test_offline_summary_has_all_sections():
    text = offline_summary(relevant_entries(ENTRIES))
    for section in ("## Problema relatado", "## Diagnóstico", "## Solução / ações realizadas",
                    "## Próximos passos", "## Referências"):
        assert section in text
    assert "erro 1045 ao logar" in text and "/sql SELECT 1" in text and "sem IA" in text


def test_long_transcripts_are_trimmed_keeping_start_and_end():
    entries = [("t", "Usuário", "INICIO")] + [("t", "SupAux", "x" * 1000)] * 100 + [
        ("t", "SupAux", "FIM")]
    text = transcript_for_llm(entries)
    assert len(text) < 31_000 and "INICIO" in text and "FIM" in text and "omitido" in text


def test_summary_command_offline(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "Ainda não há atendimento" in agent.invoke("/resumo")
    agent.invoke("nota fiscal 539 rejeitada")
    summary = agent.invoke("/resumo")
    assert "## Problema relatado" in summary and "nota fiscal 539" in summary


def test_summary_with_llm_masks_personal_data_and_counts_tokens(workdir, monkeypatch):
    import langchain_openai

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    model = ScriptedChatModel(script=[AIMessage("resposta"), AIMessage("## Problema relatado\nX")])
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: model)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent.invoke("cliente CPF 529.982.247-25 não consegue emitir nota")
    assert agent.invoke("/resumo").startswith("## Problema relatado\nX\n\n*Duração do atendimento:")
    sent = model.seen[-1][-1].content
    assert "[CPF]" in sent and "529.982.247-25" not in sent  # LGPD também no resumo
    assert agent.usage.session.requests == 2


def test_summary_falls_back_offline_without_credit(workdir, monkeypatch):
    import langchain_openai

    class Broke(ScriptedChatModel):
        def _generate(self, *a, **k):
            raise openai_quota_error()

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", lambda **kw: Broke(script=[]))
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent._record("Usuário", "erro 1045")
    summary = agent.invoke("/resumo")
    assert "sem créditos" in summary and "## Problema relatado" in summary


def test_send_summary_by_email_with_confirmation(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False, smtp_host="smtp.x",
                                              smtp_from="bot@x.com"))
    agent.invoke("erro 1045")
    drafts = []
    agent.confirm_email = lambda d: drafts.append(d) or False
    assert "cancelado" in agent.invoke("/enviar-resumo chefe@x.com")
    assert "## Problema relatado" in drafts[0].body and drafts[0].attachment_text
    assert drafts[0].subject.startswith("Resumo de atendimento")


def test_sources_command_lists_documents_as_clickable_links(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    report = agent.invoke("/fontes")
    assert "3 documento(s)" in report
    assert "[manual_login.md](file://" in report
    reply = agent.invoke("erro 1045")  # citações do modo offline também são links
    assert "](file://" in reply


def test_feedback_report(tmp_path):
    path = tmp_path / "fb.jsonl"
    assert "Nenhuma avaliação" in feedback.feedback_report(path)
    feedback.record_feedback("como emitir nota?", "Assim...", True, path)
    feedback.record_feedback("erro 9999 | tela X", "Não sei", False, path)
    path.open("a", encoding="utf-8").write("linha corrompida\n")
    report = feedback.feedback_report(path)
    assert "👍 1 · 👎 1" in report and "50% positivas" in report
    assert "erro 9999 \\| tela X" in report  # pipe escapado na tabela Markdown


def test_feedback_command(workdir, no_openai_key):
    feedback.record_feedback("pergunta ruim", "resposta", False)  # data/feedback.jsonl no workdir
    assert "pergunta ruim" in agent_mod.build_agent(AppSettings()).invoke("/feedback")
