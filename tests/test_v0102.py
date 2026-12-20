"""v0.102.0: implantação por cliente (/implantacao), com a lista de passos da equipe."""
from datetime import datetime

import pytest

import core.agent as agent_mod
from core import onboarding
from core.config import AppSettings
from core.notes import NoteBook

NOW = datetime(2026, 12, 18, 10)


@pytest.fixture
def ctx(tmp_path):
    book = NoteBook(tmp_path / "notas", author="ana")
    book.add("Padaria Silva | cliente novo")
    template = tmp_path / "implantacao.txt"
    template.write_text("# passos da equipe\n1. Instalar o banco\n2) Instalar o sistema\n- Treinar\n\n", encoding="utf-8")
    return book, onboarding.Store(local=tmp_path / "impl.json"), [template]


def run(ctx, arg, me="ana", now=NOW):
    book, store, files = ctx
    return onboarding.command(arg, store, me, book, files, now=now)


def test_template_sources(tmp_path, ctx):
    assert onboarding.template(ctx[2]) == (["Instalar o banco", "Instalar o sistema", "Treinar"], str(ctx[2][0]))
    steps, source = onboarding.template([None, tmp_path / "nao_existe.txt"])
    assert steps == onboarding.DEFAULT_STEPS and source == "lista padrão do SupAux"
    assert "1. Instalar o banco" in run(ctx, "modelo")


def test_start_mark_and_finish(ctx):
    book, store, files = ctx
    started = run(ctx, "padaria silva começar")
    assert "Implantação de **Padaria Silva** começou com 3 passos" in started and "1. ⬜ Instalar o banco" in started
    assert "já está em implantação" in run(ctx, "Padaria Silva começar")
    marked = run(ctx, "Padaria Silva feito 1")
    assert "1 de 3" in marked and "1. ✅ Instalar o banco *(18/12/2026 ana)*" in marked
    assert "não existe 7" in run(ctx, "Padaria Silva feito 7")
    assert "0 de 3" in run(ctx, "Padaria Silva desfazer 1")
    done = run(ctx, "Padaria Silva feito 1-3", now=datetime(2026, 12, 20, 9))
    assert done.startswith("🎉 Implantação de **Padaria Silva** concluída")
    assert "implantação concluída (3 passos, de 18/12/2026 a 20/12/2026)" in book.text("Padaria Silva")
    assert "concluída (3 passos, em 20/12/2026)" in onboarding.client_line(store.load(), "padaria silva")


def test_template_change_keeps_the_running_list(ctx):
    _, store, files = ctx
    run(ctx, "Padaria Silva começar")
    files[0].write_text("Outro passo\n", encoding="utf-8")
    run(ctx, "Mercado Sol começar")
    data = store.load()
    assert len(data["padaria silva"]["passos"]) == 3 and data["mercado sol"]["passos"] == ["Outro passo"]


def test_list_and_remove(ctx):
    run(ctx, "Padaria Silva começar")
    run(ctx, "Padaria Silva feito 1 2")
    run(ctx, "Mercado Sol começar")
    listing = run(ctx, "")
    assert "2 em andamento" in listing
    assert listing.index("Mercado Sol") < listing.index("Padaria Silva")  # o mais atrasado primeiro
    assert "2/3 | Treinar |" in listing
    assert "saiu da lista" in run(ctx, "Mercado Sol remover")
    assert "não está em implantação" in run(ctx, "Mercado Sol")
    assert "Diga o número" in run(ctx, "Padaria Silva feito")


def test_client_line(ctx):
    _, store, _ = ctx
    run(ctx, "Padaria Silva começar")
    run(ctx, "Padaria Silva feito 1")
    assert onboarding.client_line(store.load(), "Padaria Silva") == \
        "🧩 **Implantação:** 1 de 3 (33%); próximo: Instalar o sistema."
    assert onboarding.client_line(store.load(), "Outro") == ""


def test_app_db_storage(app_db):
    store = onboarding.Store(db=app_db)
    onboarding.command("Padaria Silva começar", store, "maria", now=NOW)
    assert "padaria silva" in onboarding.Store(db=app_db).load()


def test_agent(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent.invoke("/nota Padaria Silva | cliente")
    assert "começou com 13 passos" in agent.invoke("/implantacao Padaria Silva começar")
    agent.invoke("/implantacao Padaria Silva feito 1")
    assert "🧩 **Implantação:** 1 de 13" in agent.invoke("/cliente Padaria Silva")
