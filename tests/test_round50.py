"""Teste grátis emitido pelo servidor: assinado, uma vez por computador, sem tolerância."""
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")
import httpx  # noqa: E402

import core.agent as agent_mod  # noqa: E402
import core.license_key as license_key  # noqa: E402
from core import license as lic  # noqa: E402
from core import license_client as client  # noqa: E402
from core.config import AppSettings  # noqa: E402
from servidor_licencas.app import MAX_TRIALS_PER_ADDRESS_PER_DAY  # noqa: E402
from tests.test_round45 import NOW, TOKEN, Live  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MACHINE = "a" * 64
IDENT = ("ana", "pc1")


@pytest.fixture(scope="module")
def keys():
    return lic.generate_keys()


@pytest.fixture
def live(tmp_path, keys):
    server = Live(tmp_path, keys)
    yield server
    server.stop()


def ask(live, machine=MACHINE, analyst="ana", email="", **extra):
    return httpx.post(live.url + "/v1/teste", timeout=10,
                      json={"maquina": machine, "analista": analyst, "computador": "pc1", "email": email, **extra})


# --------------------------------- servidor ---------------------------------- #
def test_trial_is_signed_single_seat_and_14_days(live, keys):
    reply = ask(live, email="ana@empresa.com")
    assert reply.status_code == 200
    data = lic.verify(reply.json(), keys[1])
    assert data["plano"] == "teste" and data["vagas"] == 1 and data["teste"] is True
    assert data["validade"] == (NOW.date() + timedelta(days=lic.TRIAL_DAYS - 1)).isoformat()
    assert data["id"] == "TESTE-" + MACHINE[:8] and "chave" not in data  # sem chave: não renova sozinho


def test_asking_again_never_extends_the_trial(live, keys):
    first = lic.verify(ask(live).json(), keys[1])
    live.clock.now = NOW + timedelta(days=5)
    again = lic.verify(ask(live).json(), keys[1])
    assert again["validade"] == first["validade"]  # a mesma validade, não 14 dias novos
    assert lic.verify(ask(live, machine=MACHINE.upper()).json(), keys[1])["validade"] == first["validade"]


def test_trial_ends_and_cannot_be_restarted(live):
    assert ask(live).status_code == 200
    live.clock.now = NOW + timedelta(days=lic.TRIAL_DAYS - 1)  # último dia ainda vale
    assert ask(live).status_code == 200
    live.clock.now = NOW + timedelta(days=lic.TRIAL_DAYS)
    expired = ask(live)
    assert expired.status_code == 402 and "terminou" in expired.json()["detail"]
    assert ask(live, machine="b" * 64).status_code == 200  # outro computador tem o seu teste


def test_validation_and_per_address_limit(live):
    assert ask(live, machine="curto").status_code == 422
    assert httpx.post(live.url + "/v1/teste", json={"maquina": MACHINE}, timeout=10).status_code == 422
    for number in range(MAX_TRIALS_PER_ADDRESS_PER_DAY):
        assert ask(live, machine=f"{number:064d}").status_code == 200
    limited = ask(live, machine="f" * 64)
    assert limited.status_code == 429 and "amanhã" in limited.json()["detail"]
    assert ask(live, machine=f"{0:064d}").status_code == 200  # quem já tem teste não é barrado
    live.clock.now = NOW + timedelta(days=1, minutes=1)
    assert ask(live, machine="f" * 64).status_code == 200  # no dia seguinte o limite zera


def test_admin_lists_trials_with_token(live):
    ask(live, email="ana@empresa.com")
    assert httpx.get(live.url + "/admin/testes", timeout=10).status_code == 401
    rows = httpx.get(live.url + "/admin/testes", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=10).json()
    assert [(r["analista"], r["email"], r["maquina"]) for r in rows] == [("ana", "ana@empresa.com", MACHINE)]


# ------------------------------ estados da licença ------------------------------ #
def trial_license(keys, tmp_path, days_left):
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    payload = lic.issue(keys[0], "Teste (ana)", "teste", 1, NOW.date() + timedelta(days=days_left),
                        today=NOW.date())
    (data / "licenca.json").write_text(json.dumps(payload), encoding="utf-8")
    return data


@pytest.mark.parametrize("left,state,allowed", [(13, "teste", True), (3, "teste", True), (0, "teste", True),
                                                (-1, "teste_expirado", False), (-10, "teste_expirado", False)])
def test_server_trial_has_no_grace_period(keys, tmp_path, left, state, allowed):
    data = trial_license(keys, tmp_path, left)
    status = lic.evaluate(keys[1], None, data, NOW, env={}, server_trial=True)
    assert (status.state, status.allowed) == (state, allowed)
    assert status.plan == "teste" and status.days_left == left


def test_trial_messages(keys, tmp_path):
    data = trial_license(keys, tmp_path, 13)
    assert "Teste grátis até" in lic.evaluate(keys[1], None, data, NOW, env={}).message
    data = trial_license(keys, tmp_path, 2)
    assert "termina em" in lic.evaluate(keys[1], None, data, NOW, env={}).message
    data = trial_license(keys, tmp_path, -1)
    assert "terminou" in lic.evaluate(keys[1], None, data, NOW, env={}).message


def test_no_license_with_a_server_means_no_local_trial(keys, tmp_path):
    status = lic.evaluate(keys[1], None, tmp_path / "data", NOW, env={}, server_trial=True)
    assert status.state == "sem_licenca" and not status.allowed and "/licenca teste" in status.message
    assert not (tmp_path / "data" / "teste.json").exists()  # nada de teste local para reiniciar
    assert lic.evaluate(keys[1], None, tmp_path / "data", NOW, env={}).state == "teste"  # sem servidor: como antes


# ----------------------------------- cliente ----------------------------------- #
def test_machine_id_is_a_stable_hash(monkeypatch):
    first = client.machine_id()
    assert re.fullmatch(r"[0-9a-f]{64}", first) and client.machine_id() == first
    monkeypatch.setattr(client, "_raw_machine_guid", lambda: "outro-computador")
    assert client.machine_id() != first
    monkeypatch.setattr(client, "_raw_machine_guid", lambda: "")  # sem identificador do sistema
    assert re.fullmatch(r"[0-9a-f]{64}", client.machine_id())
    monkeypatch.setattr(client, "_raw_machine_guid", lambda: "mesmo")
    assert client.machine_id() == client.machine_id()
    assert "mesmo" not in client.machine_id()  # o servidor nunca vê o identificador de verdade


def test_start_trial_end_to_end(live, keys, tmp_path):
    data = tmp_path / "data"
    status = client.start_trial(keys[1], live.url, data, NOW, IDENT, "ana@empresa.com", MACHINE)
    assert status.state == "teste" and status.allowed and status.days_left == lic.TRIAL_DAYS - 1
    assert (data / "licenca.json").exists()
    again = client.start_trial(keys[1], live.url, data, NOW, IDENT, machine=MACHINE)
    assert again.days_left == status.days_left  # pedir de novo devolve o mesmo teste
    assert live.store.list_trials()[0]["email"] == "ana@empresa.com"


def test_start_trial_errors(live, keys, tmp_path):
    data = tmp_path / "data"
    with pytest.raises(lic.LicenseError, match="não consegui falar"):
        client.start_trial(keys[1], "http://127.0.0.1:9", data, NOW, IDENT, machine=MACHINE)
    with pytest.raises(lic.LicenseError, match="não está configurado"):
        client.start_trial(keys[1], "", data, NOW, IDENT, machine=MACHINE)
    with pytest.raises(lic.LicenseError, match="livre"):
        client.start_trial("", live.url, data, NOW, IDENT, machine=MACHINE)
    live.clock.now = NOW
    client.start_trial(keys[1], live.url, data, NOW, IDENT, machine=MACHINE)
    live.clock.now = NOW + timedelta(days=30)
    with pytest.raises(lic.LicenseError, match="terminou"):
        client.start_trial(keys[1], live.url, tmp_path / "d2", NOW, IDENT, machine=MACHINE)
    assert not (tmp_path / "d2" / "licenca.json").exists()


def test_trial_license_is_not_auto_renewed_and_key_activation_replaces_it(live, keys, tmp_path):
    data = tmp_path / "data"
    client.start_trial(keys[1], live.url, data, NOW, IDENT, machine=MACHINE)
    assert client.renew_if_due(keys[1], live.url, data, NOW + timedelta(days=12), IDENT) == ""
    with pytest.raises(lic.LicenseError, match="não há licença ativada por chave"):
        client.renewal_link("anual", keys[1], live.url, data)
    key = live.create(days=200)["chave"]
    status = client.activate_online(key, keys[1], live.url, data, NOW, IDENT)
    assert status.state == "ativa" and status.plan == "equipe"  # a chave troca o teste pela licença


# ------------------------------------ agente ----------------------------------- #
@pytest.fixture
def app_env(live, keys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(license_key, "PUBLIC_KEY", keys[1])
    monkeypatch.setenv("SUPAUX_SERVIDOR_LICENCAS", live.url)
    monkeypatch.setenv("SUPAUX_USUARIO", "ana")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("SUPAUX_LICENCA", raising=False)
    live.clock.now = datetime.now()
    return agent_mod.build_agent(AppSettings(save_history=False))


def test_agent_blocked_until_trial_is_requested(app_env, live):
    assert "está bloqueado" in app_env.invoke("/sql select 1")
    assert "/licenca teste" in app_env.invoke("/licenca")
    reply = app_env.invoke("/licenca teste ana@empresa.com")
    assert "Teste grátis liberado" in reply and "teste" in reply.lower()
    assert "está bloqueado" not in app_env.invoke("/sql DELETE FROM x")
    assert live.store.list_trials()[0]["email"] == "ana@empresa.com"
    assert "Teste grátis até" in app_env.invoke("/licenca")


def test_agent_warmup_tells_how_to_get_the_trial(app_env):
    notice = app_env.warmup() or ""
    assert "Licença" in notice and "/licenca teste" in notice


def test_agent_trial_in_free_build(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert "versão livre" in agent_mod.build_agent(AppSettings(save_history=False)).invoke("/licenca teste")


# -------------------------------- documentação -------------------------------- #
def test_docs_and_site_explain_the_trial():
    assert "/licenca teste" in (ROOT / "site" / "baixar" / "index.html").read_text(encoding="utf-8")
    assert "/v1/teste" in (ROOT / "servidor_licencas" / "README.md").read_text(encoding="utf-8")
    assert "/licenca teste" in (ROOT / "docs" / "manual" / "index.html").read_text(encoding="utf-8")
    assert "/licenca teste" in (ROOT / "README.md").read_text(encoding="utf-8")
    assert "/admin/testes" in (ROOT / "servidor_licencas" / "README.md").read_text(encoding="utf-8")
