"""v0.81.0: /frequentes numerado e /frequentes criar <nº> (rascunho de documento na base)."""
from datetime import datetime, timedelta

from core import report, solutions
from core.config import AppSettings


def agent_for(**kw):
    from core.agent import HybridAgent

    return HybridAgent(AppSettings(**kw))


def _conv(folder, stem, *user_msgs):
    folder.mkdir(parents=True, exist_ok=True)
    start = datetime.strptime(stem, "%Y-%m-%d_%H%M%S")
    body = "".join(f"### Usuário — {start + timedelta(minutes=i):%d/%m/%Y %H:%M:%S}\n\n{m}\n\n"
                   f"### SupAux — {start + timedelta(minutes=i, seconds=30):%d/%m/%Y %H:%M:%S}\n\nok\n\n"
                   for i, m in enumerate(user_msgs))
    (folder / f"{stem}.md").write_text("# x\n\n" + body, encoding="utf-8")


def _seed(workdir):
    folder = workdir / "data" / "conversas"
    # datas relativas a hoje: o /frequentes olha os últimos 30 dias a partir de agora
    day = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0)
    _conv(folder, f"{day - timedelta(days=4):%Y-%m-%d_%H%M%S}", "como libero o certificado digital vencido")
    _conv(folder, f"{day - timedelta(days=3):%Y-%m-%d_%H%M%S}", "certificado digital vencido, como libero")
    _conv(folder, f"{day - timedelta(days=2):%Y-%m-%d_%H%M%S}", "o certificado digital vencido não libero")


def test_frequent_groups_counts_and_variants(workdir):
    _seed(workdir)
    groups, analyzed = report.frequent_groups(report.HISTORY_DIR, datetime.now(), days=30)
    assert analyzed == 3 and groups and groups[0]["count"] == 3
    assert len(groups[0]["variants"]) == 3


def test_frequent_questions_is_numbered(workdir, no_openai_key):
    _seed(workdir)
    out = agent_for().invoke("/frequentes")
    assert "| Nº | Vezes | Exemplo" in out and "| 1 | 3 |" in out
    assert "/frequentes criar <nº>" in out


def test_frequent_create_draft(workdir, no_openai_key):
    _seed(workdir)
    agent = agent_for(knowledge_base_dir=str(workdir / "data" / "kb"))
    out = agent.invoke("/frequentes criar 1 Liberar certificado digital")
    assert "Rascunho criado a partir de 3 perguntas" in out
    drafts = list((workdir / "data" / "kb" / "solucoes").glob("*.md"))
    assert len(drafts) == 1
    text = drafts[0].read_text(encoding="utf-8")
    assert "# Liberar certificado digital" in text and "## Problema" in text and "## Solução" in text
    assert "Como as pessoas perguntaram" in text and "perguntada 3 vezes" in text


def test_frequent_create_usage_and_bounds(workdir, no_openai_key):
    _seed(workdir)
    agent = agent_for()
    assert agent.invoke("/frequentes criar").startswith("Uso: `/frequentes criar")
    assert agent.invoke("/frequentes criar abc").startswith("Uso: `/frequentes criar")
    assert "Não há a pergunta nº 9" in agent.invoke("/frequentes criar 9")


def test_save_frequent_draft_without_title_uses_question(workdir):
    path = solutions.save_frequent_draft(workdir / "kb", "erro ao emitir boleto do banco", [], 2)
    assert "erro ao emitir boleto do banco" in path.read_text(encoding="utf-8")
    assert path.parent.name == "solucoes"
