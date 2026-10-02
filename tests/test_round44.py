"""Controle de licença: arquivo assinado verificado offline, teste de 14 dias, vagas e bloqueio."""
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import yaml

import core.agent as agent_mod
import core.license_key as license_key
from core import license as lic
from core.config import AppSettings

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
NOW = datetime(2026, 10, 2, 10, 0)
TODAY = NOW.date()


@pytest.fixture(scope="module")
def keys():
    return lic.generate_keys()


def write_license(path, keys, expires, seats=3, customer="Empresa X", plan="equipe"):
    payload = lic.issue(keys[0], customer, plan, seats, expires, today=TODAY)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return payload


def evaluate(keys, tmp_path, team=None, now=NOW):
    return lic.evaluate(keys[1], team, tmp_path / "data", now, env={})


# ------------------------------- assinatura ---------------------------------- #
def test_sign_verify_and_tamper(keys):
    payload = lic.issue(keys[0], "Cliente", "empresa", 5, date(2027, 1, 1), today=TODAY)
    assert lic.verify(payload, keys[1])["vagas"] == 5
    payload["dados"]["vagas"] = 500  # adulterada
    with pytest.raises(lic.LicenseError):
        lic.verify(payload, keys[1])
    other = lic.generate_keys()  # assinada por outra chave
    with pytest.raises(lic.LicenseError):
        lic.verify(lic.issue(other[0], "C", "equipe", 1, date(2027, 1, 1)), keys[1])
    for junk in ({}, [], "x", {"dados": 1, "assinatura": "a"}):
        with pytest.raises(lic.LicenseError):
            lic.verify(junk, keys[1])


def test_issue_validates(keys):
    with pytest.raises(ValueError):
        lic.issue(keys[0], "C", "ouro", 1, date(2027, 1, 1))
    with pytest.raises(ValueError):
        lic.issue(keys[0], "C", "equipe", 0, date(2027, 1, 1))


# ------------------------------- situações ----------------------------------- #
def test_free_build_requires_nothing(tmp_path):
    status = lic.evaluate("", None, tmp_path / "data", NOW, env={})
    assert status.state == "livre" and status.allowed
    assert not (tmp_path / "data").exists()  # a versão livre não grava nada


@pytest.mark.parametrize("delta,state,allowed", [
    (400, "ativa", True), (16, "ativa", True), (15, "vencendo", True), (0, "vencendo", True),
    (-1, "tolerancia", True), (-15, "tolerancia", True), (-16, "expirada", False),
])
def test_states_by_expiry(keys, tmp_path, delta, state, allowed):
    (tmp_path / "data").mkdir(exist_ok=True)
    write_license(tmp_path / "data" / "licenca.json", keys, TODAY + timedelta(days=delta))
    status = evaluate(keys, tmp_path)
    assert (status.state, status.allowed) == (state, allowed)
    assert status.customer == "Empresa X" and status.seats == 3
    assert status.days_left == delta


def test_tampered_or_unreadable_license_is_invalid(keys, tmp_path):
    (tmp_path / "data").mkdir()
    path = tmp_path / "data" / "licenca.json"
    payload = write_license(path, keys, TODAY + timedelta(days=100))
    payload["dados"]["validade"] = "2099-01-01"
    path.write_text(json.dumps(payload), encoding="utf-8")
    status = evaluate(keys, tmp_path)
    assert status.state == "invalida" and not status.allowed
    path.write_text("{quebrado", encoding="utf-8")
    assert evaluate(keys, tmp_path).state == "invalida"


def test_trial_runs_14_days_then_blocks(keys, tmp_path):
    first = evaluate(keys, tmp_path)
    assert first.state == "teste" and first.allowed and first.days_left == 14
    assert evaluate(keys, tmp_path, now=NOW + timedelta(days=13)).days_left == 1
    last = evaluate(keys, tmp_path, now=NOW + timedelta(days=14))
    assert last.state == "teste_expirado" and not last.allowed


def test_clock_rollback_does_not_extend(keys, tmp_path):
    (tmp_path / "data").mkdir()
    write_license(tmp_path / "data" / "licenca.json", keys, TODAY + timedelta(days=5))
    later = NOW + timedelta(days=10)
    assert evaluate(keys, tmp_path, now=later).state == "tolerancia"
    assert evaluate(keys, tmp_path, now=NOW).state == "tolerancia"  # relógio voltado: vale o maior dia visto


def test_license_lookup_order(keys, tmp_path):
    team, data = tmp_path / "equipe", tmp_path / "data"
    team.mkdir(), data.mkdir()
    assert lic.find_license_file(team, data, {}) is None
    (team / "licenca.json").write_text("{}", encoding="utf-8")
    assert lic.find_license_file(team, data, {}) == team / "licenca.json"
    (data / "licenca.json").write_text("{}", encoding="utf-8")
    assert lic.find_license_file(team, data, {}) == data / "licenca.json"
    other = tmp_path / "outra.json"
    other.write_text("{}", encoding="utf-8")
    assert lic.find_license_file(team, data, {"SUPAUX_LICENCA": str(other)}) == other


def test_team_license_covers_everyone(keys, tmp_path):
    team = tmp_path / "equipe"
    team.mkdir()
    write_license(team / "licenca.json", keys, TODAY + timedelta(days=90))
    status = evaluate(keys, tmp_path, team=team)
    assert status.state == "ativa" and status.customer == "Empresa X"


# --------------------------------- vagas ------------------------------------- #
def test_seats_counted_and_over_limit_warns(keys, tmp_path):
    team = tmp_path / "equipe"
    team.mkdir()
    write_license(team / "licenca.json", keys, TODAY + timedelta(days=90), seats=2)
    for name in ("ana", "joao", "maria"):
        lic.register_seat(team, name, "pc1", NOW)
    lic.register_seat(team, "antigo", "pc2", NOW - timedelta(days=45))  # fora da janela
    assert lic.seats_used(team, NOW) == 3 and lic.seats_used(None) == 0
    status = evaluate(keys, tmp_path, team=team)
    assert status.allowed and status.seats_used == 3 and "cobre 2" in status.message
    lic.register_seat(team, "ana", "pc9", NOW)  # o mesmo analista não conta duas vezes
    assert lic.seats_used(team, NOW) == 3
    assert "3 em uso" in lic.report(status)


# -------------------------------- ativação ----------------------------------- #
def test_activate_and_command(keys, tmp_path):
    source = tmp_path / "recebida.json"
    write_license(source, keys, TODAY + timedelta(days=200))
    data = tmp_path / "data"
    status = lic.activate(str(source), keys[1], data, NOW)
    assert status.state == "ativa" and (data / "licenca.json").exists()
    bad = tmp_path / "ruim.json"
    bad.write_text("{}", encoding="utf-8")
    with pytest.raises(lic.LicenseError):
        lic.activate(str(bad), keys[1], data)
    with pytest.raises(lic.LicenseError):
        lic.activate(str(tmp_path / "nao_existe.json"), keys[1], data)
    with pytest.raises(lic.LicenseError):
        lic.activate(str(source), "", data)  # versão livre
    assert "Uso:" in lic.command("ativar", status, keys[1], data)
    assert "não ativada" in lic.command(f"ativar {bad}", status, keys[1], data)


# ---------------------------------- agente ----------------------------------- #
@pytest.fixture
def commercial(keys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(license_key, "PUBLIC_KEY", keys[1])
    monkeypatch.delenv("SUPAUX_LICENCA", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    return tmp_path


def new_agent():
    return agent_mod.build_agent(AppSettings(save_history=False))


def test_agent_free_build_unrestricted(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    agent = new_agent()
    assert "bloqueado" not in agent.invoke("/sql DELETE FROM x")
    assert "livre" in agent.invoke("/licenca").lower()
    assert not (tmp_path / "data" / "teste.json").exists()


def test_agent_expired_license_blocks_paid_but_keeps_data(commercial, keys):
    (commercial / "data").mkdir()
    write_license(commercial / "data" / "licenca.json", keys, date.today() - timedelta(days=60))
    agent = new_agent()
    for cmd in ("/sql select 1", "/tabelas", "/passar ana", "/email x", "/painel-equipe"):
        assert "🔒" in agent.invoke(cmd), cmd
    for cmd in ("/ajuda", "/manual", "/licenca", "/buscar certificado", "/historico", "/nota x"):
        assert "está bloqueado" not in agent.invoke(cmd), cmd
    assert "venceu" in agent.invoke("/licenca")
    assert "Comando desconhecido" in agent.invoke("/xyz")  # desconhecido segue como antes


def test_agent_alias_cannot_bypass_block(commercial, keys):
    (commercial / "data").mkdir()
    write_license(commercial / "data" / "licenca.json", keys, date.today() - timedelta(days=60))
    agent = new_agent()
    agent.invoke("/atalho sl = /sql")
    assert "🔒" in agent.invoke("/sl select 1")


def test_agent_activation_unlocks_immediately(commercial, keys):
    expired = commercial / "velha.json"
    write_license(expired, keys, date.today() - timedelta(days=60))
    agent = new_agent()
    agent.invoke(f"/licenca ativar {expired}")
    assert "🔒" in agent.invoke("/sql select 1")
    good = commercial / "nova.json"
    write_license(good, keys, date.today() + timedelta(days=200))
    assert "Licença ativada" in agent.invoke(f"/licenca ativar {good}")
    assert "🔒" not in agent.invoke("/sql DELETE FROM x")


def test_agent_ai_disabled_when_blocked(commercial, keys, monkeypatch):
    (commercial / "data").mkdir()
    write_license(commercial / "data" / "licenca.json", keys, date.today() - timedelta(days=60))
    agent = new_agent()
    calls = []
    monkeypatch.setattr(agent_mod.HybridAgent, "llm_available", property(lambda self: True))
    monkeypatch.setattr(agent, "_invoke_llm", lambda *a, **k: calls.append(a) or "IA")
    agent.invoke("como emitir nota fiscal?")
    assert calls == []  # sem licença, a IA não é chamada; responde pela base


def test_warmup_notice_and_seat_registered(commercial, keys, monkeypatch):
    monkeypatch.setenv("SUPAUX_USUARIO", "ana")
    team = commercial / "equipe"
    team.mkdir()
    write_license(team / "licenca.json", keys, date.today() + timedelta(days=5))
    agent = agent_mod.build_agent(AppSettings(save_history=False, team_folder=str(team)))
    notice = agent.warmup() or ""
    assert "Licença" in notice and "vence em" in notice
    assert (team / "licencas" / "ana.json").exists()


def test_free_commands_exist_in_agent(commercial):
    assert lic.FREE_COMMANDS <= new_agent().command_names()


# ------------------------------ ferramentas ---------------------------------- #
def test_vendor_tool_issues_verifiable_license(tmp_path, monkeypatch):
    from scripts import emitir_licenca

    prefix = tmp_path / "chaves"
    assert emitir_licenca.main(["chaves", "--saida", str(prefix)]) == 0
    public = (tmp_path / "chaves.publica.txt").read_text(encoding="utf-8")
    out = tmp_path / "licenca.json"
    args = ["emitir", "--chave", str(tmp_path / "chaves.privada.txt"), "--cliente", "Acme",
            "--plano", "empresa", "--vagas", "7", "--validade", "2099-12-31", "--saida", str(out)]
    assert emitir_licenca.main(args) == 0
    assert lic.verify(json.loads(out.read_text(encoding="utf-8")), public)["vagas"] == 7
    bad_date = [a if a != "2099-12-31" else "31/12/2099" for a in args]
    assert emitir_licenca.main(bad_date) == 1
    assert emitir_licenca.main(["emitir", "--chave", str(tmp_path / "x"), "--cliente", "A",
                                "--plano", "equipe", "--vagas", "1", "--validade", "2099-01-01"]) == 1


def test_private_key_never_tracked():
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "*.privada.txt" in ignore and "data/licenca.json" in ignore


def test_build_embeds_public_key_and_restores(tmp_path, monkeypatch):
    from scripts import build_exe

    fake = tmp_path / "license_key.py"
    fake.write_text('PUBLIC_KEY = ""\n', encoding="utf-8")
    monkeypatch.setattr(build_exe, "LICENSE_KEY_FILE", fake)
    original = build_exe.embed_public_key("CHAVE123")
    assert original == 'PUBLIC_KEY = ""\n' and 'PUBLIC_KEY = "CHAVE123"' in fake.read_text(encoding="utf-8")
    fake.write_text(original, encoding="utf-8")
    assert build_exe.embed_public_key("") == original and fake.read_text(encoding="utf-8") == original
    assert license_key.PUBLIC_KEY == ""  # o repositório vai sempre com a versão livre


def test_workflow_passes_key_and_cleans_trial():
    flow = yaml.safe_load((ROOT / ".github" / "workflows" / "build-exe.yml").read_text(encoding="utf-8"))
    steps = flow["jobs"]["build-exe"]["steps"]
    build = next(s for s in steps if s.get("name") == "Gerar o executável")
    assert "SUPAUX_LICENSE_PUBLIC_KEY" in build["env"]["SUPAUX_PUBLIC_KEY"]
    zipstep = next(s for s in steps if s.get("name") == "Compactar")
    assert "teste.json" in zipstep["run"] and "Compress-Archive" in zipstep["run"]
    assert zipstep["run"].index("teste.json") < zipstep["run"].index("Compress-Archive")


def test_requirements_and_docs():
    assert "cryptography" in (ROOT / "requirements.txt").read_text(encoding="utf-8")
    for doc in ("README.md", "docs/IMPLANTACAO.md", "docs/manual/index.html"):
        text = (ROOT / doc).read_text(encoding="utf-8")
        assert "/licenca" in text, doc
    assert "licencas" in (ROOT / "scripts" / "configurar_equipe.py").read_text(encoding="utf-8")
