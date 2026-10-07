"""Kit de implantação do servidor (Docker/Caddy) e verificação de prontidão para vender."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from core import license as lic
from scripts import verificar_venda as vv

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "servidor_licencas"
KEYS = lic.generate_keys()


def states(results):
    return {name: state for state, name, _ in results}


def detail(results, name):
    return next(d for _, n, d in results if n == name)


@pytest.fixture
def good_env(tmp_path):
    prices = tmp_path / "precos.json"
    prices.write_text('{"planos": {"equipe": {"mensal": 59.9, "anual": 599}}}', encoding="utf-8")
    return {"LICENCAS_CHAVE_PRIVADA": KEYS[0], "SUPAUX_PUBLIC_KEY": KEYS[1],
            "SUPAUX_LICENSE_SERVER": "https://licencas.exemplo.com.br",
            "LICENCAS_TOKEN_ADMIN": "x" * 32, "MERCADOPAGO_ACCESS_TOKEN": "APP_USR-123",
            "MERCADOPAGO_WEBHOOK_SECRET": "segredo", "LICENCAS_URL_PUBLICA": "https://licencas.exemplo.com.br",
            "LICENCAS_ARQUIVO_PRECOS": str(prices)}


@pytest.fixture
def site(tmp_path, monkeypatch):
    """Site e textos jurídicos prontos para vender (os do projeto ainda têm pendências de propósito)."""
    folder = tmp_path / "site"
    folder.mkdir()
    (folder / "config.js").write_text(
        'window.SUPAUX_SITE = {downloadUrl: "https://x.com/a.zip", contato: "v@x.com", '
        'empresa: {razaoSocial: "Acme Ltda", cnpj: "00.000.000/0001-00", encarregado: "dpo@acme.com"}};',
        encoding="utf-8")
    legal = tmp_path / "legal"
    legal.mkdir()
    for name in ("termos", "privacidade"):
        (legal / f"{name}.md").write_text("# Texto revisado\n\nSem pendências.\n", encoding="utf-8")
        (folder / name).mkdir()
        (folder / name / "index.html").write_text("<h1>Texto revisado</h1>", encoding="utf-8")
    monkeypatch.setattr(vv, "SITE_DIR", folder)
    monkeypatch.setattr(vv, "LEGAL_DIR", legal)
    return folder


# ------------------------------- chave pública ------------------------------- #
def test_public_from_private_matches_generated_pair():
    assert lic.public_from_private(KEYS[0]) == KEYS[1]
    assert lic.public_from_private("  " + KEYS[0] + "\n") == KEYS[1]
    for bad in ("", "lixo", "AAAA", KEYS[1] + "AA"):
        with pytest.raises(ValueError):
            lic.public_from_private(bad)


# -------------------------------- verificação -------------------------------- #
def test_everything_ready_has_no_failures(good_env, site):
    results = vv.run(good_env, site_dir=site)
    assert FAIL not in {s for s, _, _ in results}, results
    assert states(results)["chave pública do build"] == "ok"
    assert "equipe: mensal R$ 59.90, anual R$ 599.00" in detail(results, "preços")


FAIL = vv.FAIL


def test_private_key_problems(good_env, tmp_path):
    for env in ({}, {"LICENCAS_CHAVE_PRIVADA": "lixo"},
                {"LICENCAS_ARQUIVO_CHAVE_PRIVADA": str(tmp_path / "nao_existe.txt")}):
        results = vv.check_keys(env)
        assert [s for s, _, _ in results] == [FAIL]
    key_file = tmp_path / "privada.txt"
    key_file.write_text(KEYS[0] + "\n", encoding="utf-8")
    env = {"LICENCAS_ARQUIVO_CHAVE_PRIVADA": str(key_file), "SUPAUX_PUBLIC_KEY": KEYS[1]}
    assert states(vv.check_keys(env))["chave privada"] == "ok"


def test_public_key_mismatch_and_missing_are_failures_with_the_fix(good_env):
    other = lic.generate_keys()[1]
    results = vv.check_keys({**good_env, "SUPAUX_PUBLIC_KEY": other})
    assert states(results)["chave pública do build"] == FAIL and KEYS[1] in detail(results, "chave pública do build")
    results = vv.check_keys({**good_env, "SUPAUX_PUBLIC_KEY": ""})  # build livre: sem exigir licença
    assert states(results)["chave pública do build"] == FAIL
    assert "livre" in detail(results, "chave pública do build") and KEYS[1] in detail(results, "chave pública do build")


def test_build_server_address(good_env):
    assert states(vv.check_keys({**good_env, "SUPAUX_LICENSE_SERVER": ""}))["endereço do servidor no build"] == vv.WARN
    assert states(vv.check_keys({**good_env, "SUPAUX_LICENSE_SERVER": "http://x.com"}))["endereço do servidor no build"] == FAIL


def test_server_configuration_checks(good_env):
    assert all(s == "ok" for s, _, _ in vv.check_server_config(good_env))
    cases = {
        "token de administrador": [{"LICENCAS_TOKEN_ADMIN": ""}, {"LICENCAS_TOKEN_ADMIN": "curto"}],
        "Mercado Pago": [{"MERCADOPAGO_ACCESS_TOKEN": ""}],
        "segredo do webhook": [{"MERCADOPAGO_WEBHOOK_SECRET": ""}],
        "endereço público": [{"LICENCAS_URL_PUBLICA": ""}, {"LICENCAS_URL_PUBLICA": "http://licencas.com"},
                             {"LICENCAS_URL_PUBLICA": "https://localhost:8080"},
                             {"LICENCAS_URL_PUBLICA": "https://127.0.0.1"}],
    }
    for name, patches in cases.items():
        for patch in patches:
            assert states(vv.check_server_config({**good_env, **patch}))[name] == FAIL, (name, patch)
    test_mode = vv.check_server_config({**good_env, "MERCADOPAGO_ACCESS_TOKEN": "TEST-123"})
    assert states(test_mode)["Mercado Pago"] == vv.WARN and "TESTE" in detail(test_mode, "Mercado Pago")
    assert states(vv.check_server_config({**good_env, "MERCADOPAGO_ACCESS_TOKEN": "qualquer"}))["Mercado Pago"] == vv.WARN
    assert "webhooks/mercadopago" in detail(vv.check_server_config(good_env), "endereço público")


def test_prices_checks(good_env, tmp_path):
    example = {"LICENCAS_ARQUIVO_PRECOS": str(SERVER / "precos.exemplo.json")}
    assert "EXEMPLO" in detail(vv.check_prices(example), "preços")
    assert states(vv.check_prices(example))["preços"] == FAIL
    assert states(vv.check_prices({}))["preços"] == FAIL
    assert states(vv.check_prices({"LICENCAS_ARQUIVO_PRECOS": str(tmp_path / "nada.json")}))["preços"] == FAIL
    broken = tmp_path / "quebrado.json"
    broken.write_text('{"planos": {"ouro": {"mensal": 1}}}', encoding="utf-8")
    assert states(vv.check_prices({"LICENCAS_ARQUIVO_PRECOS": str(broken)}))["preços"] == FAIL
    assert states(vv.check_prices(good_env))["preços"] == "ok"


def test_site_config_warns_when_empty(tmp_path, site):
    assert all(s == "ok" for s, _, _ in vv.check_site(site))
    (site / "config.js").write_text('window.SUPAUX_SITE = {downloadUrl: "", contato: ""};', encoding="utf-8")
    assert [s for s, _, _ in vv.check_site(site)] == [vv.WARN, vv.WARN]
    assert [s for s, _, _ in vv.check_site(tmp_path / "sem_site")] == [vv.WARN, vv.WARN]
    assert vv.check_site()[0][0] in ("ok", vv.WARN)  # o site de verdade é lido sem erro


def test_live_check(monkeypatch):
    replies = {"/saude": (200, '{"ok":true}'), "/v1/planos": (200, '{"planos": {"equipe": {}}}'), "/": (200, "<html>")}
    monkeypatch.setattr(vv, "_get", lambda url, timeout=10.0: replies[url.removeprefix("https://x.com")])
    assert all(s == "ok" for s, _, _ in vv.check_live("https://x.com/"))
    replies["/v1/planos"] = (503, "")
    assert states(vv.check_live("https://x.com"))["planos publicados"] == FAIL
    replies["/v1/planos"] = (200, '{"planos": {}}')
    assert states(vv.check_live("https://x.com"))["planos publicados"] == FAIL
    replies["/v1/planos"] = (200, "não é json")
    assert states(vv.check_live("https://x.com"))["planos publicados"] == FAIL
    replies.update({"/saude": (0, "connection refused"), "/": (502, "")})
    out = states(vv.check_live("https://x.com"))
    assert out["servidor no ar"] == FAIL and out["site"] == vv.WARN
    assert states(vv.check_live("http://x.com"))["servidor no ar"] == FAIL


def test_get_reports_unreachable_server():
    status, message = vv._get("http://127.0.0.1:9/saude", timeout=2)
    assert status == 0 and message


def test_main_exit_codes(good_env, site, monkeypatch, capsys):
    for name in list(os.environ):
        if name.startswith(("LICENCAS_", "MERCADOPAGO_", "SUPAUX_PUBLIC_KEY", "SUPAUX_LICENSE_SERVER")):
            monkeypatch.delenv(name)
    assert vv.main([]) == 1
    assert "Corrija as falhas" in capsys.readouterr().out
    for name, value in good_env.items():
        monkeypatch.setenv(name, value)
    assert vv.main([]) == 0
    assert "Pronto para vender" in capsys.readouterr().out


# ------------------------------ kit de implantação ------------------------------ #
def copy_sources():
    sources = []
    for line in (SERVER / "Dockerfile").read_text(encoding="utf-8").splitlines():
        if line.startswith("COPY "):
            *srcs, dest = line.split()[1:]
            sources += [(src, dest) for src in srcs]
    return sources


def test_dockerfile_copies_exist_and_are_not_ignored():
    sources = copy_sources()
    assert len(sources) >= 5
    ignored = [l.strip() for l in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines() if l.strip()]
    for src, _ in sources:
        assert (ROOT / src).exists(), src
        assert not any(src == i or src.startswith(i.rstrip("/") + "/") for i in ignored), f"{src} está no .dockerignore"


def test_image_contents_are_enough_to_run_the_server(tmp_path):
    """Monta só o que o Dockerfile copia e sobe o servidor sem Qt nem LangChain."""
    pytest.importorskip("fastapi")  # o servidor roda em Linux; o job do Windows não instala o FastAPI
    for src, dest in copy_sources():  # mesma regra do COPY do Docker
        source, target = ROOT / src, tmp_path / dest
        if source.is_dir():
            shutil.copytree(source, target, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        elif dest.endswith("/"):
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target / source.name)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    prices = tmp_path / "precos.json"
    prices.write_text('{"planos": {"equipe": {"anual": 100}}}', encoding="utf-8")
    script = f"""
import sys
sys.modules["PyQt6"] = None; sys.modules["langchain_core"] = None; sys.modules["langgraph"] = None
from servidor_licencas.__main__ import build_from_env
from fastapi.testclient import TestClient
app = build_from_env({{"LICENCAS_CHAVE_PRIVADA": {KEYS[0]!r}, "LICENCAS_BANCO": "x.db", "LICENCAS_TOKEN_ADMIN": "t",
    "MERCADOPAGO_ACCESS_TOKEN": "tk", "MERCADOPAGO_WEBHOOK_SECRET": "s", "LICENCAS_ARQUIVO_PRECOS": {str(prices)!r},
    "LICENCAS_URL_PUBLICA": "https://l.exemplo.com", "LICENCAS_PASTA_SITE": "site"}})
c = TestClient(app)
assert c.get("/saude").json() == {{"ok": True}}
assert "SupAux" in c.get("/").text and "Planos" in c.get("/planos/").text
assert c.get("/manual/").status_code == 200 and c.get("/v1/planos").json()["planos"]["equipe"]["anual"] == 100.0
print("IMAGEM OK")
"""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    result = subprocess.run([sys.executable, "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert "IMAGEM OK" in result.stdout, result.stderr[-2000:]


def test_compose_and_caddy_files():
    compose = yaml.safe_load((SERVER / "docker-compose.yml").read_text(encoding="utf-8"))
    app, proxy = compose["services"]["servidor"], compose["services"]["caddy"]
    assert "ports" not in app and app["expose"] == ["8080"]  # só o Caddy enxerga o servidor
    assert app["env_file"] == ".env" and app["environment"]["LICENCAS_URL_PUBLICA"] == "https://${DOMINIO}"
    assert any(v.startswith("./precos.json:") and v.endswith(":ro") for v in app["volumes"])
    assert any(v.startswith("dados:/dados") for v in app["volumes"])
    assert sorted(proxy["ports"]) == ["443:443", "80:80"] and proxy["depends_on"] == ["servidor"]
    assert {"dados", "caddy_dados", "caddy_config"} <= set(compose["volumes"])
    caddy = (SERVER / "Caddyfile").read_text(encoding="utf-8")
    assert "{$DOMINIO}" in caddy and "reverse_proxy servidor:8080" in caddy
    dockerfile = (SERVER / "Dockerfile").read_text(encoding="utf-8")
    assert "USER supaux" in dockerfile and "HEALTHCHECK" in dockerfile and "/saude" in dockerfile
    assert "PyQt6" not in dockerfile and "requirements.txt" in dockerfile


def test_env_example_lists_the_variables_and_has_no_secrets():
    text = (SERVER / ".env.exemplo").read_text(encoding="utf-8")
    values = dict(re.findall(r"^([A-Z_]+)=(.*)$", text, re.M))
    for name in ("DOMINIO", "LICENCAS_CHAVE_PRIVADA", "LICENCAS_TOKEN_ADMIN", "MERCADOPAGO_ACCESS_TOKEN",
                 "MERCADOPAGO_WEBHOOK_SECRET"):
        assert name in values, name
    assert all(v == "" or v.endswith(".exemplo.com.br") for v in values.values())  # nada de segredo de verdade
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for entry in ("servidor_licencas/.env", "servidor_licencas/precos.json", "servidor_licencas/*.db"):
        assert entry in ignore, entry


def test_guide_covers_every_step_and_docs_link_to_it():
    guide = (ROOT / "docs" / "COLOCAR_A_VENDA.md").read_text(encoding="utf-8")
    for needle in ("emitir_licenca.py chaves", "Access Token", "/webhooks/mercadopago", "precos.json",
                   "docker compose up", "SUPAUX_LICENSE_PUBLIC_KEY", "SUPAUX_LICENSE_SERVER",
                   "verificar_venda.py", "TEST-", "cartões de teste", "backup"):
        assert needle in guide, needle
    assert "COLOCAR_A_VENDA" in (SERVER / "README.md").read_text(encoding="utf-8")
    assert "verificar_venda" in (ROOT / "README.md").read_text(encoding="utf-8")
