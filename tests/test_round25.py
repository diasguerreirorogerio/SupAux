"""Tabela de comandos, atalhos personalizados e 'você quis dizer'."""
import pytest

import core.agent as agent_mod
from core import aliases
from core.config import AppSettings


@pytest.fixture
def agent(workdir, no_openai_key):
    return agent_mod.build_agent(AppSettings(save_history=False))


# ----------------------------- tabela de comandos ---------------------------- #
def test_command_table_routes_and_progress(agent):
    steps = []
    agent.on_progress = steps.append
    assert agent.invoke("/ajuda").startswith("**Comandos disponíveis**")
    assert agent.invoke("/HELP") == agent.invoke("/?")  # maiúsculas e apelidos
    assert agent.invoke("/sql").startswith("Uso: `/sql SELECT ...`")
    assert steps[-1] == "Consultando o banco de dados"
    agent.invoke("/reindexar")
    assert steps[-1] == "Reindexando a base de conhecimento"
    assert "/rodar" in agent.command_names() and "/atalho" in agent.command_names()


def test_unknown_command_suggests(agent):
    assert "Você quis dizer `/rodar`" in agent.invoke("/rodr bloqueios")
    reply = agent.invoke("/xyzzy")
    assert reply == "Comando desconhecido: `/xyzzy`. Digite `/ajuda`."


# --------------------------------- atalhos ----------------------------------- #
def test_parse_line():
    assert aliases.parse_line("SL = /rodar  sessoes_lentas  minutos=5") == (
        "sl", "/rodar sessoes_lentas minutos=5")
    assert aliases.parse_line("/ok=/modelo chamado_resolvido") == ("ok", "/modelo chamado_resolvido")
    for bad in ("# comentário = /x", "sem igual", "nome = texto sem barra", "nome com espaço = /x",
                "= /x", "x" * 25 + " = /x"):
        assert aliases.parse_line(bad) is None, bad


def test_add_list_remove(tmp_path):
    path = tmp_path / "atalhos.txt"
    builtins = {"/rodar", "/sql"}
    assert "Atalho criado: `/sl`" in aliases.add("sl = /rodar sessoes_lentas", builtins, path)
    assert "já é um comando" in aliases.add("sql = /rodar x", builtins, path)
    assert "a si mesmo" in aliases.add("loop = /loop", builtins, path)
    assert "Uso:" in aliases.add("bobagem", builtins, path)
    aliases.add("sl = /rodar sessoes_lentas minutos=2", builtins, path)  # redefine
    assert path.read_text(encoding="utf-8").count("sl =") == 1
    assert aliases.load(path) == {"/sl": ("/rodar sessoes_lentas minutos=2", "local")}
    assert "removido" in aliases.add("remover sl", builtins, path)
    assert "Não há atalho" in aliases.add("remover sl", builtins, path)
    assert aliases.load(path) == {}


def test_team_aliases_and_precedence(tmp_path):
    local, team = tmp_path / "local.txt", tmp_path / "team.txt"
    team.write_text("sl = /rodar da_equipe\nb = /rodar bloqueios\nsql = /rodar x\n", encoding="utf-8")
    local.write_text("sl = /rodar minha\n", encoding="utf-8")
    found = aliases.load(local, team)
    assert found["/sl"] == ("/rodar minha", "local") and found["/b"] == ("/rodar bloqueios", "equipe")
    text = aliases.catalog(found, {"/sql"})
    assert "| `/b` 👥 | `/rodar bloqueios` |" in text
    assert "`/sql` 👥 | `/rodar x` *(ignorado: já é um comando)*" in text


def test_alias_runs_command_with_extra_args(agent, workdir):
    (workdir / "data" / "modelos").mkdir(parents=True, exist_ok=True)
    (workdir / "data" / "modelos" / "resolvido.md").write_text(
        "# Resolvido\nOlá {cliente}, resolvido!", encoding="utf-8")
    assert "Atalho criado" in agent.invoke("/atalho ok = /modelo resolvido")
    assert agent.invoke("/ok cliente=Maria") == "Olá Maria, resolvido!"
    assert "`/ok`" in agent.invoke("/atalhos")
    assert "já é um comando" in agent.invoke("/atalho buscar = /procurar")


def test_alias_cannot_chain_into_another_alias(agent):
    agent.invoke("/atalho a = /b")
    agent.invoke("/atalho b = /a")
    reply = agent.invoke("/a")
    assert reply.startswith("Comando desconhecido: `/b`")  # sem laço infinito


def test_aliases_show_in_autocomplete(agent):
    agent.invoke("/atalho sl = /rodar sessoes_lentas minutos=5")
    commands = {c: d for c, _, d in agent.completion_catalog().commands}
    assert commands["/sl"] == "atalho → /rodar sessoes_lentas minutos=5"


def test_team_alias_via_team_folder(workdir, no_openai_key):
    team = workdir / "rede"
    team.mkdir()
    (team / "atalhos.txt").write_text("st = /status\n", encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings(save_history=False, team_folder=str(team)))
    assert "**SupAux:** versão" in agent.invoke("/st")
