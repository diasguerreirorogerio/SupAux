"""v0.77.0: /solucao (salvar resposta na base), /procurar com trecho da resposta, /nova."""


from core import history
from core.config import AppSettings


def agent_for(settings=None):
    from core.agent import HybridAgent

    return HybridAgent(settings or AppSettings())


def _conv(folder, stem, *entries):
    """entries: (quem, texto)..."""
    folder.mkdir(parents=True, exist_ok=True)
    from datetime import datetime, timedelta

    start = datetime.strptime(stem, "%Y-%m-%d_%H%M%S")
    body = "".join(f"### {who} — {start + timedelta(minutes=i):%d/%m/%Y %H:%M:%S}\n\n{t}\n\n"
                   for i, (who, t) in enumerate(entries))
    (folder / f"{stem}.md").write_text("# x\n\n" + body, encoding="utf-8")


# --------------------------------- /solucao --------------------------------- #
def test_solution_without_an_answer_yet(workdir, no_openai_key):
    assert "Ainda não há uma resposta" in agent_for().invoke("/solucao")


def test_solution_saves_the_last_answer_to_the_knowledge_base(workdir, no_openai_key):
    agent = agent_for(AppSettings(knowledge_base_dir=str(workdir / "data" / "kb")))
    agent.invoke("/ajuda")  # comandos não viram material
    assert "Ainda não há uma resposta" in agent.invoke("/solucao")
    agent.invoke("como corrigir a nota fiscal rejeitada com código 539")
    out = agent.invoke("/solucao Nota fiscal rejeitada 539")
    assert "Solução **Nota fiscal rejeitada 539** salva na base" in out and "compartilhada" not in out
    files = list((workdir / "data" / "kb" / "solucoes").glob("*.md"))
    assert len(files) == 1
    text = files[0].read_text(encoding="utf-8")
    assert "# Nota fiscal rejeitada 539" in text and "## Problema" in text and "## Solução" in text
    assert "código 539" in text


def test_solution_uses_the_question_as_title_when_omitted(workdir, no_openai_key):
    agent = agent_for(AppSettings(knowledge_base_dir=str(workdir / "kb")))
    agent.invoke("erro ao emitir boleto do banco XPTO")
    agent.invoke("/solucao")
    [f] = list((workdir / "kb" / "solucoes").glob("*.md"))
    assert "erro ao emitir boleto do banco XPTO" in f.read_text(encoding="utf-8")


def test_solution_goes_to_the_team_base_when_configured(workdir, no_openai_key):
    team = workdir / "equipe"
    (team / "base").mkdir(parents=True)
    agent = agent_for(AppSettings(knowledge_base_dir=str(workdir / "kb"), team_folder=str(team)))
    agent.invoke("certificado digital vencido")
    out = agent.invoke("/solucao Certificado vencido")
    assert "compartilhada com a equipe" in out
    assert list((team / "base" / "solucoes").glob("*.md"))
    assert not (workdir / "kb" / "solucoes").exists()


# ----------------------- answer snippet in history/search ----------------------- #
def test_answer_snippet_picks_a_real_answer():
    text = ("### Usuário — 03/11/2026 09:00:00\n\nerro 1045\n\n"
            "### SupAux — 03/11/2026 09:00:05\n\nO erro 1045 é acesso negado: desbloqueie em bloqueado_ate.\n\n")
    assert "acesso negado" in history.answer_snippet(text)
    assert history.answer_snippet("### Usuário — 03/11/2026 09:00:00\n\nsó pergunta\n\n") == ""


def test_answer_snippet_prefers_the_matching_answer():
    text = ("### Usuário — 03/11/2026 09:00:00\n\noi\n\n"
            "### SupAux — 03/11/2026 09:00:05\n\nprimeira resposta sobre boleto\n\n"
            "### Usuário — 03/11/2026 09:02:00\n\ne a nota?\n\n"
            "### SupAux — 03/11/2026 09:02:05\n\nsegunda resposta sobre nota fiscal\n\n")
    assert "nota fiscal" in history.answer_snippet(text, "nota")


def test_answer_snippet_skips_system_notices():
    text = ("### Usuário — 03/11/2026 09:00:00\n\nx\n\n"
            "### SupAux — 03/11/2026 09:00:05\n\n⚠ IA indisponível.\n\n"
            "### SupAux — 03/11/2026 09:01:05\n\nresposta de verdade aqui\n\n")
    assert history.answer_snippet(text) == "resposta de verdade aqui"


def test_history_report_with_answer_column(workdir):
    folder = workdir / "conversas"
    _conv(folder, "2026-11-10_090000", ("Usuário", "problema na nota fiscal"),
          ("SupAux", "reenvie a nota fiscal pelo menu Fiscal após corrigir o CFOP"))
    from datetime import date

    plain = history.history_report(folder, "nota", today=date(2026, 11, 18))
    assert "Resposta" not in plain
    rich = history.history_report(folder, "nota", today=date(2026, 11, 18), with_answer=True)
    assert "Resposta |" in rich and "reenvie a nota fiscal" in rich


def test_search_shows_answer_from_past_conversations(workdir, no_openai_key):
    folder = workdir / "data" / "conversas"
    _conv(folder, "2026-11-10_090000", ("Usuário", "como libero o certificado digital"),
          ("SupAux", "instale o certificado no repositório de máquina, não de usuário"))
    out = agent_for().invoke("/procurar certificado digital")
    assert "💬 Conversas anteriores" in out and "instale o certificado" in out


# ----------------------------------- /nova ----------------------------------- #
def test_new_conversation_resets(workdir, no_openai_key):
    agent = agent_for()
    agent.invoke("primeira pergunta do atendimento")
    assert agent._history_file is not None
    out = agent.invoke("/nova")
    assert "Conversa nova" in out and "no histórico" in out
    assert agent._history_file is None and agent.transcript == []


def test_new_conversation_without_history_setting(workdir, no_openai_key):
    agent = agent_for(AppSettings(save_history=False))
    agent.invoke("pergunta")
    out = agent.invoke("/nova")
    assert "Conversa nova" in out and "no histórico" not in out


def test_new_conversation_when_empty(workdir, no_openai_key):
    out = agent_for().invoke("/nova")
    assert "Conversa nova" in out and "no histórico" not in out
