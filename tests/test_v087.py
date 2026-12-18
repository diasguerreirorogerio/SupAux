"""v0.87.0: /acessar — máquina do cliente pelo RGConnect, a partir das notas."""
import socket

import core.agent as agent_mod
from core import remote_access
from core.config import AppSettings


def test_valid_host_rejects_anything_that_could_break_the_rdp_file():
    assert remote_access.valid_host("caixa01")
    assert remote_access.valid_host("caixa01.rgconnect.internal")
    assert remote_access.valid_host("100.64.0.7")
    assert remote_access.valid_host("192-168-0-50-via-7")
    for bad in ("", "caixa 01", "caixa01\nfull address:s:outro", "-caixa", "a..b", "x;y", "c:\\x"):
        assert not remote_access.valid_host(bad), bad


def test_normalize_adds_the_rgconnect_domain_only_to_short_names():
    assert remote_access.normalize("Caixa01") == "caixa01.rgconnect.internal"
    assert remote_access.normalize("caixa01.rgconnect.internal") == "caixa01.rgconnect.internal"
    assert remote_access.normalize("100.64.0.7") == "100.64.0.7"
    assert remote_access.normalize("caixa01", "vpn.empresa") == "caixa01.vpn.empresa"
    assert remote_access.normalize("caixa01", "") == "caixa01"


def test_machines_in_notes_newest_first_without_duplicates():
    texts = ["rgconnect: caixa01",
             "trocou o certificado",
             "RGConnect = servidor01 (servidor), caixa01 *(joao)*",
             "Rg Connect: `100.64.0.9`"]
    assert remote_access.machines_in(texts) == ["100.64.0.9", "servidor01.rgconnect.internal",
                                                "caixa01.rgconnect.internal"]
    assert remote_access.machines_in(["sem máquina aqui"]) == []


def test_report_with_links_and_reasons(tmp_path):
    answers = {"caixa01.rgconnect.internal": (True, "respondeu"),
               "servidor01.rgconnect.internal": (False, "não respondeu")}
    out = remote_access.report("Padaria Silva", list(answers), "https://painel.exemplo",
                               folder=tmp_path, check=lambda h: answers[h])
    assert "🟢 `caixa01.rgconnect.internal`" in out and "🔴 `servidor01" in out
    assert "abrir Área de Trabalho Remota](file:" in out and "Painel do RGConnect: https://painel.exemplo" in out
    files = list(tmp_path.glob("*.rdp"))
    assert len(files) == 2
    content = sorted(f.read_bytes().decode("ascii") for f in files)[0]
    assert content.startswith("full address:s:caixa01.rgconnect.internal\r\n")
    assert "prompt for credentials:i:1" in content and "password" not in content.lower()
    none = remote_access.report("Padaria Silva", [], folder=tmp_path)
    assert "rgconnect: caixa01" in none


def test_probe_explains_unknown_name_and_closed_port(monkeypatch):
    def unknown(*a, **k):
        raise socket.gaierror("x")

    monkeypatch.setattr(socket, "create_connection", unknown)
    ok, msg = remote_access.probe("caixa01.rgconnect.internal")
    assert ok is None and "RGConnect está ligado" in msg

    def refused(*a, **k):
        raise ConnectionRefusedError()

    monkeypatch.setattr(socket, "create_connection", refused)
    ok, msg = remote_access.probe("caixa01.rgconnect.internal")
    assert ok is False and "100.64.0.0/10" in msg


def test_panel_link_only_http():
    assert remote_access.panel_link(" https://vpn.exemplo/painel ") == "https://vpn.exemplo/painel"
    assert remote_access.panel_link("javascript:alert(1)") == ""
    assert remote_access.panel_link("file:///c:/x") == ""


def test_command_in_the_chat(workdir, no_openai_key, monkeypatch):
    monkeypatch.setattr(remote_access, "probe", lambda host, **k: (False, "não respondeu"))
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "Nenhum cliente com máquina" in agent.invoke("/acessar")
    agent.invoke("/nota Padaria Silva | trocou o certificado")
    assert "Nenhuma máquina do RGConnect" in agent.invoke("/acessar Padaria Silva")
    agent.invoke("/nota Padaria Silva | rgconnect: caixa01")
    out = agent.invoke("/acessar padaria silva")
    assert "Acesso remoto a Padaria Silva" in out and "caixa01.rgconnect.internal" in out
    assert "🔴" in out and ".rdp" in out
    assert "caixa01.rgconnect.internal" in agent.invoke("/acessar")
    direct = agent.invoke("/acessar 100.64.0.9")
    assert "`100.64.0.9`" in direct
