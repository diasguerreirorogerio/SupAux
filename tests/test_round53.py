"""Base de conhecimento viva: /lacunas descobre o que falta a partir dos 👎 repetidos."""
from datetime import datetime
from pathlib import Path

import pytest

import core.agent as agent_mod
from core import knowledge_gaps as kg
from core.config import AppSettings
from rag.glossary import Glossary

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 10, 7, 10, 0)


def fb(question, day, positive=False, answer="resposta ruim", hour=9):
    return {"quando": f"2026-09-{day:02d}T{hour:02d}:00:00", "avaliacao": "positiva" if positive else "negativa",
            "pergunta": question, "resposta": answer}


REJEICAO = ["Como resolver a rejeição 539 duplicidade de NF-e?", "rejeição 539 nota fiscal duplicidade",
            "cliente com rejeicao 539, duplicidade na nota"]


def three_days():
    return [fb(q, 10 + i) for i, q in enumerate(REJEICAO)]


# ----------------------------- semelhança entre perguntas ----------------------------- #
def test_tokens_drop_accents_stopwords_and_plurals():
    words = kg.tokens("O cliente não consegue emitir as notas na SEFAZ, rejeição 539!")
    assert {"emitir", "nota", "sefaz", "rejeicao", "539"} <= words
    assert not words & {"cliente", "nao", "as", "na", "o"}
    assert kg.tokens("") == frozenset() and kg.tokens("de da do") == frozenset()


def test_similar_questions_score_high_and_unrelated_low():
    a, b = kg.tokens(REJEICAO[0]), kg.tokens(REJEICAO[1])
    assert kg.similarity(a, b) >= kg.THRESHOLD
    assert kg.similarity(a, kg.tokens("impressora fiscal travou no caixa 2")) == 0
    assert kg.similarity(frozenset(), a) == 0


# ------------------------------------- lacunas ------------------------------------- #
def test_three_bad_ratings_on_different_days_make_a_gap():
    gaps = kg.find_gaps(three_days())
    assert len(gaps) == 1 and gaps[0].count == 3 and gaps[0].days == 3
    assert "cliente com rejeicao" in gaps[0].question.lower() or gaps[0].question == " ".join(REJEICAO[-1].split())


def test_two_ratings_are_not_enough_and_the_threshold_is_configurable():
    entries = three_days()[:2]
    assert kg.find_gaps(entries) == []
    assert len(kg.find_gaps(entries, min_count=2)) == 1


def test_same_question_on_the_same_day_counts_once():
    spam = [fb(REJEICAO[0], 10, hour=h) for h in range(9, 15)]  # 6 cliques no mesmo dia
    assert kg.find_gaps(spam) == []
    assert kg.find_gaps(spam + [fb(REJEICAO[1], 11), fb(REJEICAO[2], 12)])[0].count == 3


def test_unrelated_questions_form_separate_groups_ranked_by_count():
    other = [fb("impressora fiscal travou no caixa", d) for d in (1, 2, 3, 4)]
    gaps = kg.find_gaps(three_days() + other)
    assert [g.count for g in gaps] == [4, 3]
    assert "impressora" in gaps[0].question


def test_positive_rating_afterwards_closes_the_gap_by_itself():
    entries = three_days() + [fb("rejeição 539 nota fiscal duplicidade", 20, positive=True)]
    assert kg.find_gaps(entries) == []
    before = [fb("rejeição 539 nota fiscal duplicidade", 1, positive=True)] + three_days()
    assert len(kg.find_gaps(before)) == 1  # a 👍 era anterior aos 👎: continua faltando
    unrelated = three_days() + [fb("impressora travou", 20, positive=True)]
    assert len(kg.find_gaps(unrelated)) == 1


def test_malformed_entries_are_ignored():
    junk = [{}, {"avaliacao": "negativa"}, {"avaliacao": "negativa", "pergunta": "", "quando": "x"},
            {"avaliacao": "negativa", "pergunta": "de da do", "quando": "2026-09-01T00:00:00"}]
    assert kg.find_gaps(junk + three_days())[0].count == 3


# ------------------------------------- comando ------------------------------------- #
@pytest.fixture
def env(tmp_path):
    return {"state": kg.GapState(tmp_path / "lacunas.json"), "drafts": tmp_path / "rascunhos", "kb": tmp_path / "base"}


def run(arg, entries, env):
    return kg.command(arg, entries, env["kb"], env["state"], env["drafts"], NOW)


def test_report_lists_gaps_with_numbers_and_actions(env):
    text = run("", three_days(), env)
    assert "Lacunas na base (1)" in text and "| 1 |" in text and "/lacunas criar" in text
    assert "Nenhuma lacuna" in run("", [], env)


def test_create_draft_has_problem_variations_and_failed_answers(env):
    entries = [fb(q, 10 + i, answer=f"resposta errada {i}") for i, q in enumerate(REJEICAO)]
    text = run("criar 1 Rejeição 539 (duplicidade)", entries, env)
    assert "Rascunho criado" in text
    files = list(env["drafts"].glob("*.md"))
    assert len(files) == 1 and "rejeicao_539" in files[0].name
    body = files[0].read_text(encoding="utf-8")
    for needle in ("# Rejeição 539 (duplicidade)", "recebeu 👎 3 vezes", "## Problema", "Como as pessoas perguntaram",
                   "## Solução", "escreva aqui", "mal avaliadas", "resposta errada", str(env["kb"])):
        assert needle in body, needle
    assert not (env["kb"]).exists()  # o rascunho não entra na base (nem na busca) até você mover


def test_creating_a_draft_closes_the_gap_and_ignore_too(env):
    run("criar 1", three_days(), env)
    assert "Nenhuma lacuna" in run("", three_days(), env)
    other = [fb("impressora fiscal travou no caixa", d) for d in (1, 2, 3)]
    assert "ignorada" in run("ignorar 1", other, env)
    assert "Nenhuma lacuna" in run("", other, env)
    assert kg.GapState(env["state"].path).is_closed(kg.tokens("impressora travou caixa"))  # persiste em disco


def test_closed_gap_reopens_only_for_a_different_problem(env):
    run("ignorar 1", three_days(), env)
    other = [fb("backup do banco falhou ontem", d) for d in (21, 22, 23)]
    assert "Lacunas na base (1)" in run("", three_days() + other, env)


def test_invalid_numbers_and_empty_state(env):
    for arg in ("criar", "criar 0", "criar 9", "ignorar x"):
        assert "Informe o número" in run(arg, three_days(), env)
    assert "Não há lacunas" in run("criar 1", [], env)
    assert env["drafts"].exists() is False


def test_two_drafts_with_the_same_title_do_not_overwrite(env):
    gap = kg.find_gaps(three_days())[0]
    first = kg.create_draft(gap, env["kb"], "Mesmo título", env["drafts"], NOW)
    second = kg.create_draft(gap, env["kb"], "Mesmo título", env["drafts"], NOW)
    assert first != second and first.exists() and second.exists()


# --------------------------------------- aviso ---------------------------------------- #
def test_notice_appears_once_per_new_gap(env):
    assert kg.notice(three_days(), env["state"]) .startswith("📚 **1 lacuna(s)")
    assert kg.notice(three_days(), env["state"]) == ""  # não insiste
    again = kg.GapState(env["state"].path)
    assert kg.notice(three_days(), again) == ""  # nem depois de reabrir o app
    more = three_days() + [fb("impressora fiscal travou no caixa", d) for d in (1, 2, 3)]
    assert "2 lacuna(s)" in kg.notice(more, again)
    assert kg.notice([], again) == "" and again.notified == 0  # lacunas sumiram: zera o contador


# --------------------------------------- agente --------------------------------------- #
def test_agent_command_notice_and_license_group(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    import json
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "feedback.jsonl").write_text(
        "\n".join(json.dumps(e, ensure_ascii=False) for e in three_days()) + "\n", encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "/lacunas" in agent.command_names()
    notice = agent.warmup() or ""
    assert "lacuna(s) na base" in notice
    assert "Lacunas na base (1)" in agent.invoke("/lacunas")
    reply = agent.invoke("/lacunas criar 1 Rejeição 539")
    assert "Rascunho criado" in reply and list((tmp_path / "data" / "lacunas").glob("*.md"))
    assert "Nenhuma lacuna" in agent.invoke("/lacunas")
    assert "lacuna(s) na base" not in (agent.warmup() or "")


def test_docs_mention_the_feature():
    for doc in ("README.md", "docs/manual/index.html", "CHANGELOG.md"):
        assert "/lacunas" in (ROOT / doc).read_text(encoding="utf-8"), doc


# ------------------------------------ glossário ------------------------------------ #
SHORT, LONG = "NF travada 539", "a nota fiscal do cliente está travada com erro 539 duplicidade"


def nf_glossary(tmp_path, text="nf = nota fiscal = nfe\n"):
    path = tmp_path / "glossario.txt"
    path.write_text(text, encoding="utf-8")
    return Glossary([path])


def alternating():
    return [fb(SHORT, 1), fb(LONG, 2), fb(SHORT, 3)]


def test_without_the_glossary_nf_and_nota_fiscal_do_not_meet():
    assert kg.similarity(kg.tokens(SHORT), kg.tokens(LONG)) < kg.THRESHOLD
    assert kg.find_gaps(alternating()) == []  # só 2 + 1: nenhuma chega a 3


def test_glossary_synonyms_join_the_questions(tmp_path):
    glossary = nf_glossary(tmp_path)
    assert kg.similarity(kg.tokens(SHORT, glossary), kg.tokens(LONG, glossary)) >= kg.THRESHOLD
    gaps = kg.find_gaps(alternating(), glossary=glossary)
    assert len(gaps) == 1 and gaps[0].count == 3


def test_glossary_never_merges_unrelated_questions(tmp_path):
    glossary = nf_glossary(tmp_path)
    entries = [fb("NF travada 539", 1), fb("impressora fiscal travou no caixa", 2), fb("backup falhou ontem", 3)]
    assert kg.find_gaps(entries, glossary=glossary) == []


def test_glossary_also_closes_a_gap_with_a_positive_in_other_words(tmp_path):
    glossary = nf_glossary(tmp_path)
    entries = alternating() + [fb("nota fiscal travada 539", 20, positive=True)]
    assert kg.find_gaps(entries, glossary=glossary) == []


def test_tokens_with_glossary_are_a_superset_and_handle_missing_files(tmp_path):
    glossary = nf_glossary(tmp_path)
    assert kg.tokens(SHORT) <= kg.tokens(SHORT, glossary) and "fiscal" in kg.tokens(SHORT, glossary)
    empty = Glossary([tmp_path / "nao_existe.txt"])
    assert kg.tokens(SHORT, empty) == kg.tokens(SHORT)


def test_agent_uses_its_glossary_for_gaps(tmp_path, monkeypatch):
    import json

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "glossario.txt").write_text("nf = nota fiscal = nfe\n", encoding="utf-8")
    (tmp_path / "data" / "feedback.jsonl").write_text(
        "\n".join(json.dumps(e, ensure_ascii=False) for e in alternating()) + "\n", encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "Lacunas na base (1)" in agent.invoke("/lacunas")
