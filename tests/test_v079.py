"""v0.79.0: no modo offline, quando a base não ajuda, o SupAux busca a resposta em conversas anteriores."""
from datetime import datetime, timedelta

from core.config import AppSettings


def agent_for(**kw):
    from core.agent import HybridAgent

    return HybridAgent(AppSettings(**kw))


def _conv(folder, stem, *entries):
    folder.mkdir(parents=True, exist_ok=True)
    start = datetime.strptime(stem, "%Y-%m-%d_%H%M%S")
    body = "".join(f"### {who} — {start + timedelta(minutes=i):%d/%m/%Y %H:%M:%S}\n\n{t}\n\n"
                   for i, (who, t) in enumerate(entries))
    (folder / f"{stem}.md").write_text("# x\n\n" + body, encoding="utf-8")


def test_offline_finds_a_similar_past_answer(workdir, no_openai_key):
    _conv(workdir / "data" / "conversas", "2026-11-10_090000",
          ("Usuário", "como libero o certificado digital bloqueado"),
          ("SupAux", "instale o certificado no repositório de máquina, não de usuário"))
    out = agent_for().invoke("preciso liberar o certificado digital de novo")
    assert "Você já atendeu algo parecido" in out
    assert "instale o certificado" in out and "/continuar 2026-11-10_090000" in out


def test_offline_with_nothing_mentions_conversations(workdir, no_openai_key):
    out = agent_for().invoke("pergunta totalmente inédita sobre xyz")
    assert "nem nas suas conversas anteriores" in out


def test_offline_past_answers_ignored_when_unrelated(workdir, no_openai_key):
    _conv(workdir / "data" / "conversas", "2026-11-10_090000",
          ("Usuário", "impressora fiscal não imprime cupom"),
          ("SupAux", "troque a bobina e reinicie o equipamento"))
    out = agent_for().invoke("erro ao emitir nota fiscal eletrônica rejeitada")
    assert "Você já atendeu" not in out  # nada parecido o suficiente


def test_offline_combines_kb_and_past_conversations(workdir, no_openai_key):
    kb = workdir / "data" / "knowledge_base"
    kb.mkdir(parents=True, exist_ok=True)
    (kb / "nf.md").write_text("# Nota fiscal\n\nA nota fiscal rejeitada com 539 é duplicidade após "
                              "cancelamento.", encoding="utf-8")
    _conv(workdir / "data" / "conversas", "2026-11-10_090000",
          ("Usuário", "nota fiscal rejeitada codigo 539"),
          ("SupAux", "reenvie a nota após aguardar a baixa do cancelamento no SEFAZ"))
    agent = agent_for(knowledge_base_dir=str(kb))
    agent.warmup()
    out = agent.invoke("nota fiscal rejeitada 539 o que fazer")
    assert "base de conhecimento" in out and "Você já atendeu algo parecido" in out
    assert "reenvie a nota" in out


def test_past_answers_helper_without_history(workdir, no_openai_key):
    assert agent_for()._past_answers("qualquer coisa") == ""
