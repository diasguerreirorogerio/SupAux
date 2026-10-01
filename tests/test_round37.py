"""Uso em equipe: notas compartilhadas, auditoria central e aviso de versão nova."""
import json
from datetime import datetime

import core.agent as agent_mod
from core import notes, query_log as ql, team
from core.config import APP_VERSION, AppSettings
from tools import database_tools as db

R = db.QueryResult


# ------------------------------- identidade ---------------------------------- #
def test_user_and_machine_names(monkeypatch):
    monkeypatch.setenv("SUPAUX_USUARIO", "Maria Silva")
    assert team.user_name() == "maria_silva"
    monkeypatch.setenv("SUPAUX_USUARIO", "")
    monkeypatch.setattr(team.getpass, "getuser", lambda: "JOÃO.Souza")
    assert team.user_name() == "joao.souza"
    assert team.machine_name()
    assert team.audit_file(team.Path("X")).parent.name == "auditoria"


# ------------------------------- notas --------------------------------------- #
def test_team_notes_are_shared_and_merged(tmp_path):
    local, shared = tmp_path / "local", tmp_path / "equipe" / "notas"
    notes.add_note("Padaria Silva | nota antiga só minha", local, datetime(2026, 9, 1, 8, 0))
    maria = notes.NoteBook(local, shared, author="maria")
    joao = notes.NoteBook(tmp_path / "local_joao", shared, author="joao")
    assert "compartilhada com a equipe" in maria.add("Padaria Silva | trocou certificado",
                                                       datetime(2026, 10, 1, 9, 0))
    joao.add("padaria silva | ligou de novo", datetime(2026, 10, 1, 10, 0))
    assert (shared / "padaria_silva" / "maria.md").exists()
    assert (shared / "padaria_silva" / "joao.md").exists()  # cada um no seu arquivo

    title, entries = maria.load("Padaria Silva")
    assert title == "Padaria Silva"
    assert [e[1] for e in entries] == ["nota antiga só minha", "trocou certificado *(maria)*",
                                       "ligou de novo *(joao)*"]  # em ordem de data
    assert joao.names() == ["Padaria Silva"]  # João vê o cliente sem nota local
    assert "ligou de novo *(joao)*" in joao.text("Padaria Silva").splitlines()[2]
    assert "Notas compartilhadas com a equipe" in joao.catalog()
    assert "trocou certificado" in joao.raw_text("padaria_silva")


def test_team_folder_unavailable_falls_back_to_local(tmp_path):
    blocker = tmp_path / "arquivo"
    blocker.write_text("x", encoding="utf-8")  # "pasta" que não pode ser criada
    book = notes.NoteBook(tmp_path / "local", blocker / "notas", author="maria")
    reply = book.add("Cliente X | anotação")
    assert "só neste computador" in reply
    assert book.load("Cliente X")[1][0][1] == "anotação"


def test_agent_uses_team_notes(workdir, no_openai_key, monkeypatch):
    monkeypatch.setenv("SUPAUX_USUARIO", "ana")
    shared = workdir / "equipe"
    agent = agent_mod.build_agent(AppSettings(save_history=False, team_folder=str(shared)))
    assert "compartilhada" in agent.invoke("/nota Mercado Bom | sem internet na filial")
    assert (shared / "notas" / "mercado_bom" / "ana.md").exists()
    assert "sem internet na filial *(ana)*" in agent.invoke("/cliente Mercado Bom")
    catalog = agent.completion_catalog()
    assert ("Mercado Bom", "1 nota(s)") in catalog.args["/cliente"]
    assert "Mercado Bom" in agent.invoke("/procurar filial")


# ------------------------------ auditoria ------------------------------------ #
def test_team_audit_records_everyone(tmp_path):
    folder = tmp_path / "auditoria"
    maria = ql.QueryLog(tmp_path / "m.jsonl", team_file=folder / "maria_pc1.jsonl",
                        user="maria", machine="pc1")
    joao = ql.QueryLog(tmp_path / "j.jsonl", enabled=False,
                       team_file=folder / "joao_pc2.jsonl", user="joao", machine="pc2")
    maria.record(source="sql", sql="SELECT 1", params=None, profile="Produção",
                 result=R(["x"], [(1,)], False), now=datetime(2026, 10, 1, 9, 0))
    joao.record(source="ia", sql="SELECT 2", params=None, profile="",
                now=datetime(2026, 10, 1, 9, 30))
    assert not (tmp_path / "j.jsonl").exists()  # histórico pessoal desligado...
    assert (folder / "joao_pc2.jsonl").exists()  # ...mas a auditoria da empresa vale
    entry = json.loads((folder / "maria_pc1.jsonl").read_text(encoding="utf-8"))
    assert entry["usuario"] == "maria" and entry["maquina"] == "pc1"

    text = ql.report(maria, "equipe")
    assert text.index("| joao | IA |") < text.index("| maria | /sql |")  # recentes primeiro
    only = ql.report(maria, "equipe maria")
    assert "| maria |" in only and "joao" not in only


def test_team_audit_without_team_folder(tmp_path):
    assert "não está configurada" in ql.report(ql.QueryLog(tmp_path / "l.jsonl"), "equipe")


def test_agent_writes_team_audit(workdir, no_openai_key, monkeypatch):
    monkeypatch.setenv("SUPAUX_USUARIO", "ana")
    monkeypatch.setattr(db, "_run_readonly_query",
                        lambda sql, cfg, params=None: R(["x"], [(1,)], False))
    shared = workdir / "equipe"
    agent = agent_mod.build_agent(AppSettings(save_history=False, team_folder=str(shared)))
    agent.invoke("/sql SELECT 1")
    files = list((shared / "auditoria").glob("ana_*.jsonl"))
    assert len(files) == 1
    assert "| ana | /sql |" in agent.invoke("/consultas-executadas equipe")


# -------------------------------- versão ------------------------------------- #
def test_newer_version_notice(tmp_path):
    assert team.newer_version(None, "0.36.0") == ""
    assert team.newer_version(tmp_path, "0.36.0") == ""  # sem versao.txt
    (tmp_path / "versao.txt").write_text("0.36.0\n", encoding="utf-8")
    assert team.newer_version(tmp_path, "0.36.0") == ""
    (tmp_path / "versao.txt").write_text("﻿0.40.1\nBaixe em \\\\srv\\SupAux\\instalador",
                                         encoding="utf-8")
    text = team.newer_version(tmp_path, "0.36.0")
    assert text.startswith("🆕 **Versão 0.40.1 do SupAux disponível** (você usa a 0.36.0).")
    assert "Baixe em" in text
    assert team.newer_version(tmp_path, "0.100.0") == ""  # compara números, não texto
    (tmp_path / "versao.txt").write_text("lixo", encoding="utf-8")
    assert team.newer_version(tmp_path, "0.36.0") == ""


def test_warmup_shows_newer_version(workdir, no_openai_key):
    shared = workdir / "equipe"
    shared.mkdir()
    major = int(APP_VERSION.split(".")[0]) + 1
    (shared / "versao.txt").write_text(f"{major}.0.0\n", encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings(save_history=False, team_folder=str(shared)))
    assert f"Versão {major}.0.0 do SupAux disponível" in (agent.warmup() or "")
