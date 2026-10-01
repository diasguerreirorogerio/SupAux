"""/comparar: a mesma consulta em dois bancos, mostrando só as diferenças."""
import json

import pytest

import core.agent as agent_mod
from core import db_compare
from core.config import AppSettings
from tests.conftest import pg_settings
from tools import database_tools as db
from tools import saved_queries as saved

R = db.QueryResult


# --------------------------------- diferença --------------------------------- #
def test_split_profiles():
    known = {"producao", "homologacao", "banco novo"}
    is_profile = lambda n: n.lower() in known  # noqa: E731
    assert db_compare.split_profiles("Producao Homologacao SELECT 1", is_profile) == \
        (["Producao", "Homologacao"], "SELECT 1")
    assert db_compare.split_profiles('"Banco Novo" producao bloqueios x=1', is_profile) == \
        (["Banco Novo", "producao"], "bloqueios x=1")
    assert db_compare.split_profiles("homologacao SELECT 1", is_profile) == \
        (["homologacao"], "SELECT 1")
    assert db_compare.split_profiles("SELECT 1", is_profile) == ([], "SELECT 1")


def test_compare_by_key():
    cols = ["parametro", "valor"]
    a = R(cols, [("timeout", 30), ("versao", "4.2"), ("so_prod", "x")], False)
    b = R(cols, [("timeout", 60), ("versao", "4.2"), ("so_homolog", None)], False)
    text = db_compare.compare(a, b, "Produção", "Homologação")
    assert text.startswith("## Produção × Homologação")
    assert "**Só em Produção** (1)" in text and "- parametro=so_prod, valor=x" in text
    assert "**Só em Homologação** (1)" in text and "valor=NULL" in text
    assert "parametro=timeout: `valor`: 30 → 60" in text
    assert "*1 linha(s) iguais nos dois bancos.*" in text


def test_compare_equal_and_without_key():
    a = R(["login"], [("maria",), ("joao",)], False)
    assert "✅ Resultados iguais nos dois bancos (2 linha(s))" in \
        db_compare.compare(a, R(["login"], [("joao",), ("maria",)], False), "A", "B")
    dup = R(["status", "n"], [("ok", 1), ("ok", 1)], False)  # 1ª coluna repetida: linha inteira
    text = db_compare.compare(dup, R(["status", "n"], [("ok", 1)], False), "A", "B")
    assert "**Só em A** (1)" in text and "status=ok, n=1" in text


def test_compare_different_columns_and_truncation():
    text = db_compare.compare(R(["a", "b"], [], False), R(["a"], [], False), "A", "B")
    assert "colunas são diferentes" in text and "**A:** `a`, `b`" in text
    text = db_compare.compare(R(["a"], [], True), R(["a"], [], False), "A", "B")
    assert "truncado" in text


def test_compare_limits_listing():
    a = R(["id", "v"], [(i, i) for i in range(30)], False)
    text = db_compare.compare(a, R(["id", "v"], [], False), "A", "B")
    assert "**Só em A** (30)" in text and "… e mais 10" in text


# ---------------------------------- comando ---------------------------------- #
PROFILES = [{"name": "Produção", "host": "prod", "database": "erp", "user": "leitor"},
            {"name": "Homologação", "host": "homolog", "database": "erp", "user": "leitor"}]


def make_agent(profiles=PROFILES, active="Produção"):
    return agent_mod.build_agent(AppSettings(
        save_history=False, db_profiles_json=json.dumps(profiles), active_db_profile=active,
        pg_host="prod", pg_database="erp"))


def test_command_compares_profiles(workdir, no_openai_key, monkeypatch):
    calls = []

    def fake_run(sql, cfg, params=None):
        calls.append((cfg.profile, cfg.host, sql, params))
        rows = [("timeout", "30")] if cfg.profile == "Produção" else [("timeout", "60")]
        return R(["parametro", "valor"], rows, False)

    monkeypatch.setattr(db, "run_readonly_query", fake_run)
    agent = make_agent()
    reply = agent.invoke("/comparar producao homologacao SELECT parametro, valor FROM config")
    assert "## Produção × Homologação" in reply and "`valor`: 30 → 60" in reply
    assert [(c[0], c[1]) for c in calls] == [("Produção", "prod"), ("Homologação", "homolog")]

    calls.clear()  # um perfil só: banco ativo × perfil
    agent.invoke("/comparar homologacao SELECT parametro, valor FROM config")
    assert [c[0] for c in calls] == ["Produção", "Homologação"]


def test_command_with_saved_query(workdir, no_openai_key, monkeypatch):
    folder = workdir / "data" / "consultas"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "parametro.sql").write_text(
        "-- Parâmetro do sistema\nSELECT nome FROM config WHERE nome = :nome", encoding="utf-8")
    monkeypatch.setattr(saved, "QUERIES_DIR", folder)
    seen = []
    monkeypatch.setattr(db, "run_readonly_query",
                        lambda sql, cfg, params=None: seen.append(params) or R(["nome"], [], False))
    reply = make_agent().invoke("/comparar Produção Homologação parametro nome=timeout")
    assert seen == [{"nome": "timeout"}] * 2 and "✅ Resultados iguais" in reply


def test_command_errors(workdir, no_openai_key, monkeypatch):
    agent = make_agent()
    assert agent.invoke("/comparar").startswith("Uso: `/comparar")
    assert "`Homologação`" in agent.invoke("/comparar SELECT 1")
    assert agent.invoke("/comparar producao homologacao DELETE FROM x").startswith("⛔")
    assert "mesmo banco" in agent.invoke("/comparar producao SELECT 1")

    def failing(sql, cfg, params=None):
        if cfg.profile == "Homologação":
            raise db.DatabaseUnavailable("sem rede")
        return R(["a"], [], False)

    monkeypatch.setattr(db, "run_readonly_query", failing)
    assert agent.invoke("/comparar producao homologacao SELECT 1") == \
        "⚠ Homologação indisponível: sem rede"
    catalog = agent.completion_catalog()
    assert "/comparar" in [c[0] for c in catalog.commands]
    assert [a[0] for a in catalog.args["/comparar"]] == ["Produção", "Homologação"]


@pytest.mark.skipif(pg_settings() is None, reason="SUPAUX_TEST_PG_HOST não definido")
def test_command_on_real_database(workdir, no_openai_key):
    cfg = pg_settings()
    same = {"host": cfg["host"], "port": cfg["port"], "database": cfg["database"],
            "user": cfg["readonly_user"]}
    agent = make_agent([dict(same, name="Produção"), dict(same, name="Cópia")])
    reply = agent.invoke("/comparar Produção Cópia SELECT login FROM usuarios ORDER BY login")
    assert "## Produção × Cópia" in reply and "✅ Resultados iguais" in reply
