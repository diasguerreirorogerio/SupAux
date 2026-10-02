"""Servidor de licenças (chaves, vagas por analista, administração) e ativação/renovação online."""
import json
import sys
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import yaml

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")
import httpx  # noqa: E402
import uvicorn  # noqa: E402

import core.agent as agent_mod  # noqa: E402
import core.license_key as license_key  # noqa: E402
from core import license as lic  # noqa: E402
from core import license_client as client  # noqa: E402
from core.config import AppSettings  # noqa: E402
from servidor_licencas.app import create_app  # noqa: E402
from servidor_licencas.store import Store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TOKEN = "segredo-admin"
NOW = datetime(2026, 10, 2, 10, 0)


class Clock:
    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now


class Live:
    """Servidor de verdade (uvicorn numa thread, porta livre): o cliente fala HTTP de verdade."""

    def __init__(self, tmp_path, keys, token=TOKEN):
        self.clock = Clock()
        self.keys = keys
        self.store = Store(tmp_path / "licencas.db")
        app = create_app(self.store, keys[0], token, self.clock)
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0,
                                                    log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.time() + 10
        while not self.server.started and time.time() < deadline:
            time.sleep(0.02)
        port = self.server.servers[0].sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"

    def stop(self):
        self.server.should_exit = True
        self.thread.join(timeout=10)

    def admin(self, method, path, token=TOKEN, **kwargs):
        headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
        return httpx.request(method, self.url + path, headers=headers, timeout=10, **kwargs)

    def create(self, vagas=2, days=200, plano="equipe", cliente="Empresa X"):
        body = {"cliente": cliente, "plano": plano, "vagas": vagas,
                "validade": (NOW.date() + timedelta(days=days)).isoformat()}
        return self.admin("POST", "/admin/licencas", json=body).json()

    def ask(self, key, analyst="ana", machine="pc1"):
        return httpx.post(self.url + "/v1/licenca", timeout=10,
                          json={"chave": key, "analista": analyst, "computador": machine})


@pytest.fixture(scope="module")
def keys():
    return lic.generate_keys()


@pytest.fixture
def live(tmp_path, keys):
    server = Live(tmp_path, keys)
    yield server
    server.stop()


# ---------------------------------- servidor --------------------------------- #
def test_admin_requires_token(tmp_path, keys, live):
    assert live.admin("GET", "/admin/licencas", token=None).status_code == 401
    assert live.admin("GET", "/admin/licencas", token="errado").status_code == 401
    assert live.admin("GET", "/admin/licencas").status_code == 200
    (tmp_path / "fechado").mkdir()
    closed = Live(tmp_path / "fechado", keys, token="")
    try:
        assert closed.admin("GET", "/admin/licencas", token="qualquer").status_code == 503
    finally:
        closed.stop()
    assert httpx.get(live.url + "/saude").json() == {"ok": True}


def test_admin_lifecycle(live):
    row = live.create(vagas=3)
    key = row["chave"]
    assert key.startswith("SUPX-") and row["situacao"] == "ativa" and row["vagas"] == 3
    assert live.admin("POST", "/admin/licencas", json={"cliente": "A", "plano": "ouro", "vagas": 1,
                                                       "validade": "2027-01-01"}).status_code == 422
    assert [r["chave"] for r in live.admin("GET", "/admin/licencas").json()] == [key]
    assert live.admin("POST", f"/admin/licencas/{key}/vagas", json={"vagas": 9}).json()["vagas"] == 9
    old = row["validade"]
    assert live.admin("POST", f"/admin/licencas/{key}/renovar", json={"validade": old}).status_code == 422
    new = (date.fromisoformat(old) + timedelta(days=365)).isoformat()
    assert live.admin("POST", f"/admin/licencas/{key}/renovar", json={"validade": new}).json()["validade"] == new
    assert live.admin("POST", f"/admin/licencas/{key}/suspender").json()["situacao"] == "suspensa"
    assert live.admin("POST", f"/admin/licencas/{key}/reativar").json()["situacao"] == "ativa"
    assert live.admin("GET", "/admin/licencas/SUPX-NADA-NADA-NADA").status_code == 404
    detail = live.admin("GET", f"/admin/licencas/{key.lower()}").json()  # a chave não diferencia caixa
    assert detail["chave"] == key and detail["ativos"] == []


def test_issued_license_is_signed_and_verifiable(live, keys):
    key = live.create()["chave"]
    reply = live.ask(key)
    assert reply.status_code == 200
    data = lic.verify(reply.json(), keys[1])
    assert data["cliente"] == "Empresa X" and data["vagas"] == 2 and data["chave"] == key
    assert data["validade"] == (NOW.date() + timedelta(days=200)).isoformat()


def test_unknown_suspended_and_expired_keys(live):
    assert live.ask("SUPX-AAAA-BBBB-CCCC").status_code == 404
    key = live.create()["chave"]
    live.admin("POST", f"/admin/licencas/{key}/suspender")
    assert live.ask(key).status_code == 403
    live.admin("POST", f"/admin/licencas/{key}/reativar")
    assert live.ask(key).status_code == 200
    live.clock.now = NOW + timedelta(days=201)
    expired = live.ask(key)
    assert expired.status_code == 402 and "venceu" in expired.json()["detail"]


def test_seats_are_per_analyst_in_a_30_day_window(live):
    key = live.create(vagas=2)["chave"]
    assert live.ask(key, "ana", "pc1").status_code == 200
    assert live.ask(key, "joao", "pc2").status_code == 200
    full = live.ask(key, "maria", "pc3")
    assert full.status_code == 409 and "ana, joao" in full.json()["detail"]
    assert live.ask(key, "ana", "notebook").status_code == 200  # a mesma pessoa em outro PC não ocupa vaga
    assert live.ask(key, "ANA ", "pc1").status_code == 200  # nome normalizado
    live.clock.now = NOW + timedelta(days=31)  # ana e joao saíram da janela
    assert live.ask(key, "maria", "pc3").status_code == 200
    detail = live.admin("GET", f"/admin/licencas/{key}").json()
    assert "maria" in detail["ativos"] and len(detail["ativacoes"]) == 4
    assert live.admin("POST", f"/admin/licencas/{key}/vagas", json={"vagas": 5}).status_code == 200
    assert live.ask(key, "pedro", "pc9").status_code == 200


def test_invalid_requests_rejected(live):
    assert httpx.post(live.url + "/v1/licenca", json={"chave": "x"}, timeout=10).status_code == 422


# ----------------------------------- cliente --------------------------------- #
IDENT = ("ana", "pc1")


def test_looks_like_key():
    assert client.looks_like_key("SUPX-ABCD-2345-WXYZ") and client.looks_like_key(" supx-abcd-2345-wxyz ")
    for text in ("C:\\licenca.json", "SUPX-ABC-1234-5678", "licenca.json", ""):
        assert not client.looks_like_key(text)


def test_activate_online_end_to_end(live, keys, tmp_path):
    key = live.create()["chave"]
    data = tmp_path / "data"
    status = client.activate_online(key, keys[1], live.url, data, NOW, IDENT)
    assert status.state == "ativa" and status.customer == "Empresa X" and (data / "licenca.json").exists()
    assert lic.evaluate(keys[1], None, data, NOW, env={}).state == "ativa"  # depois, 100% offline


def test_activate_online_errors(live, keys, tmp_path):
    data = tmp_path / "data"
    with pytest.raises(lic.LicenseError, match="desconhecida"):
        client.activate_online("SUPX-AAAA-BBBB-CCCC", keys[1], live.url, data, NOW, IDENT)
    key = live.create(vagas=1)["chave"]
    client.activate_online(key, keys[1], live.url, data, NOW, IDENT)
    with pytest.raises(lic.LicenseError, match="vaga"):
        client.activate_online(key, keys[1], live.url, tmp_path / "d2", NOW, ("joao", "pc2"))
    with pytest.raises(lic.LicenseError, match="não consegui falar"):
        client.activate_online(key, keys[1], "http://127.0.0.1:9", data, NOW, IDENT)
    with pytest.raises(lic.LicenseError, match="não está configurado"):
        client.activate_online(key, keys[1], "", data, NOW, IDENT)
    with pytest.raises(lic.LicenseError, match="livre"):
        client.activate_online(key, "", live.url, data, NOW, IDENT)
    assert not (tmp_path / "d2").exists()  # falhou: nada foi gravado


def test_client_rejects_license_signed_by_another_server(tmp_path):
    impostor = Live(tmp_path, lic.generate_keys())
    try:
        key = impostor.create()["chave"]
        genuine_public = lic.generate_keys()[1]
        with pytest.raises(lic.LicenseError, match="assinatura"):
            client.activate_online(key, genuine_public, impostor.url, tmp_path / "data", NOW, IDENT)
        assert not (tmp_path / "data" / "licenca.json").exists()
    finally:
        impostor.stop()


def test_renew_if_due(live, keys, tmp_path):
    key = live.create(days=30)["chave"]  # vence em 30 dias: dentro da janela de renovação
    data = tmp_path / "data"
    client.activate_online(key, keys[1], live.url, data, NOW, IDENT)
    new = (NOW.date() + timedelta(days=395)).isoformat()
    live.admin("POST", f"/admin/licencas/{key}/renovar", json={"validade": new})
    notice = client.renew_if_due(keys[1], live.url, data, NOW, IDENT)
    assert "renovada" in notice and new[:4] in notice
    assert lic.evaluate(keys[1], None, data, NOW, env={}).days_left == 395
    assert client.renew_if_due(keys[1], live.url, data, NOW, IDENT) == ""  # longe do vencimento


def test_renew_once_per_day_and_silent_when_offline(live, keys, tmp_path):
    key = live.create(days=10)["chave"]
    data = tmp_path / "data"
    client.activate_online(key, keys[1], live.url, data, NOW, IDENT)
    assert client.renew_if_due(keys[1], "http://127.0.0.1:9", data, NOW, IDENT) == ""  # sem servidor
    new = (NOW.date() + timedelta(days=375)).isoformat()
    live.admin("POST", f"/admin/licencas/{key}/renovar", json={"validade": new})
    assert client.renew_if_due(keys[1], live.url, data, NOW, IDENT) == ""  # já tentou hoje
    assert "renovada" in client.renew_if_due(keys[1], live.url, data, NOW + timedelta(days=1), IDENT)


def test_renew_skips_file_licenses_and_free_builds(live, keys, tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    file_license = lic.issue(keys[0], "X", "equipe", 1, NOW.date() + timedelta(days=5), today=NOW.date())
    (data / "licenca.json").write_text(json.dumps(file_license), encoding="utf-8")  # sem "chave"
    assert client.renew_if_due(keys[1], live.url, data, NOW, IDENT) == ""
    assert client.renew_if_due("", live.url, data, NOW, IDENT) == ""
    assert client.renew_if_due(keys[1], "", data, NOW, IDENT) == ""


def test_server_url_from_env_or_build(monkeypatch):
    assert client.server_url({"SUPAUX_SERVIDOR_LICENCAS": " https://lic.exemplo.com.br/ "}) == "https://lic.exemplo.com.br"
    monkeypatch.setattr(license_key, "SERVER_URL", "https://build.exemplo.com/")
    assert client.server_url({}) == "https://build.exemplo.com"


# ---------------------------------- no agente -------------------------------- #
def test_agent_activates_by_key(live, keys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(license_key, "PUBLIC_KEY", keys[1])
    monkeypatch.setenv("SUPAUX_SERVIDOR_LICENCAS", live.url)
    monkeypatch.setenv("SUPAUX_USUARIO", "ana")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("SUPAUX_LICENCA", raising=False)
    key = live.create()["chave"]
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    # sem licença (e teste vencido), os comandos pagos ficam bloqueados
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "data" / "teste.json").write_text('{"inicio": "2020-01-01"}', encoding="utf-8")
    assert "está bloqueado" in agent.invoke("/sql select 1")
    reply = agent.invoke(f"/licenca ativar {key}")
    assert "Licença ativada" in reply and "Empresa X" in reply
    assert "está bloqueado" not in agent.invoke("/sql DELETE FROM x")
    assert "não ativada" in agent.invoke("/licenca ativar SUPX-AAAA-BBBB-CCCC")


def test_agent_message_without_server_configured(keys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(license_key, "PUBLIC_KEY", keys[1])
    monkeypatch.delenv("SUPAUX_SERVIDOR_LICENCAS", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "SUPAUX_SERVIDOR_LICENCAS" in agent.invoke("/licenca ativar SUPX-AAAA-BBBB-CCCC")


# ------------------------------ implantação/docs ----------------------------- #
def test_server_entrypoint_config(tmp_path, keys):
    from servidor_licencas.__main__ import build_from_env

    with pytest.raises(SystemExit):
        build_from_env({})
    key_file = tmp_path / "privada.txt"
    key_file.write_text(keys[0], encoding="utf-8")
    app = build_from_env({"LICENCAS_ARQUIVO_CHAVE_PRIVADA": str(key_file),
                          "LICENCAS_BANCO": str(tmp_path / "x.db"), "LICENCAS_TOKEN_ADMIN": "t"})
    assert app.title.startswith("Servidor de licenças")


def test_build_embeds_server_url(tmp_path, monkeypatch):
    from scripts import build_exe

    fake = tmp_path / "license_key.py"
    fake.write_text('PUBLIC_KEY = ""\nSERVER_URL = ""\n', encoding="utf-8")
    monkeypatch.setattr(build_exe, "LICENSE_KEY_FILE", fake)
    original = build_exe.embed_public_key("CHAVE", "https://lic.exemplo.com")
    text = fake.read_text(encoding="utf-8")
    assert 'PUBLIC_KEY = "CHAVE"' in text and 'SERVER_URL = "https://lic.exemplo.com"' in text
    fake.write_text(original, encoding="utf-8")
    assert license_key.SERVER_URL == "" and license_key.PUBLIC_KEY == ""  # repositório = versão livre


def test_workflow_and_docs():
    flow = yaml.safe_load((ROOT / ".github" / "workflows" / "build-exe.yml").read_text(encoding="utf-8"))
    build = next(s for s in flow["jobs"]["build-exe"]["steps"] if s.get("name") == "Gerar o executável")
    assert "SUPAUX_LICENSE_SERVER" in build["env"]["SUPAUX_LICENSE_SERVER"]
    readme = (ROOT / "servidor_licencas" / "README.md").read_text(encoding="utf-8")
    for needle in ("LICENCAS_CHAVE_PRIVADA", "LICENCAS_TOKEN_ADMIN", "/admin/licencas", "SUPAUX_SERVIDOR_LICENCAS"):
        assert needle in readme, needle
    assert "servidor_licencas" in (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
    for doc in ("README.md", "docs/IMPLANTACAO.md", "docs/manual/index.html"):
        assert "SUPX-" in (ROOT / doc).read_text(encoding="utf-8"), doc
