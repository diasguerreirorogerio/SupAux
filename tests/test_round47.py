"""Site do SupAux e painel do cliente: páginas, segurança da conta, pagamento e licença pelo painel."""
import shutil
import subprocess
import sys
from datetime import timedelta
from html.parser import HTMLParser
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")
import httpx  # noqa: E402

from core import license as lic  # noqa: E402
from scripts import gerar_site  # noqa: E402
from servidor_licencas.portal import Limiter, Sessions, same_email  # noqa: E402
from tests.test_round46 import NOW, Shop  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
sys.path.insert(0, str(ROOT))


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs, self.images, self.h1, self.scripts = [], [], 0, []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "h1":
            self.h1 += 1
        if tag == "a" and attrs.get("href"):
            self.refs.append(attrs["href"])
        if tag in ("link",) and attrs.get("href"):
            self.refs.append(attrs["href"])
        if tag == "script" and attrs.get("src"):
            self.scripts.append(attrs["src"])
            self.refs.append(attrs["src"])
        if tag == "img":
            self.images.append(attrs)
            self.refs.append(attrs.get("src", ""))


def parsed(path: str) -> tuple[Links, str]:
    html = gerar_site.target(path).read_text(encoding="utf-8")
    links = Links()
    links.feed(html)
    return links, html


def resolves(ref: str) -> bool:
    ref = ref.split("#")[0].split("?")[0]
    if ref.startswith("/manual/"):
        target = ROOT / "docs" / "manual" / ref.removeprefix("/manual/")
        return target.is_file() or (target / "index.html").is_file()
    target = SITE / ref.lstrip("/")
    return target.is_file() or (target / "index.html").is_file()


# ---------------------------------- páginas ---------------------------------- #
def test_site_is_up_to_date_with_generator():
    assert gerar_site.build(check=True) == []  # rode: python scripts/gerar_site.py


def test_every_page_is_well_formed_and_links_resolve():
    navs = set()
    for path in gerar_site.PAGES:
        links, html = parsed(path)
        assert html.startswith("<!doctype html>") and '<html lang="pt-BR">' in html, path
        assert links.h1 == 1, f"{path}: precisa de um único h1"
        assert "<title>" in html and 'name="description"' in html, path
        assert all(img.get("alt") for img in links.images), f"{path}: imagem sem alt"
        for ref in links.refs:
            if ref.startswith(("http", "mailto:", "data:")):
                continue
            assert resolves(ref), f"{path}: link quebrado {ref}"
        navs.add(gerar_site.nav_html(path).replace(' aria-current="page"', ""))
    assert len(navs) == 1  # o menu é o mesmo em todas as páginas
    for href, _ in gerar_site.NAV:
        assert resolves(href), href


def test_account_and_plans_pages_have_the_elements_the_script_needs():
    needed = {"/planos/": ["plans", "buy", "total", "buy-error"],
              "/retorno/": ["status"],
              "/conta/": ["login", "login-error", "dashboard", "summary", "renew", "renew-error",
                          "renew-note", "analysts", "orders", "file", "logout", "who"]}
    for path, ids in needed.items():
        html = gerar_site.target(path).read_text(encoding="utf-8")
        for name in ids:
            assert f'id="{name}"' in html, f"{path}: falta #{name}"
    for path, page in (("/planos/", "planos"), ("/retorno/", "retorno"), ("/conta/", "conta")):
        assert f'data-page="{page}"' in gerar_site.target(path).read_text(encoding="utf-8")


def test_script_never_writes_server_text_as_html():
    js = (SITE / "app.js").read_text(encoding="utf-8")
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(",
                      "new Function"):
        assert forbidden not in js, forbidden
    assert "textContent" in js


@pytest.mark.skipif(shutil.which("node") is None, reason="node não instalado")
def test_script_syntax_is_valid():
    for name in ("app.js", "config.js"):
        result = subprocess.run(["node", "--check", str(SITE / name)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr


def test_config_has_the_documented_keys():
    cfg = (SITE / "config.js").read_text(encoding="utf-8")
    for key in ("apiBase", "downloadUrl", "contato"):
        assert key in cfg
    assert (SITE / "favicon.ico").stat().st_size > 100 and (SITE / "style.css").exists()


# ------------------------------------ sessão ----------------------------------- #
def test_sessions_sign_expire_and_reject_tampering():
    sessions = Sessions("chave-privada-a")
    token = sessions.issue("SUPX-AAAA-BBBB-CCCC", NOW)
    assert sessions.read(token, NOW) == "SUPX-AAAA-BBBB-CCCC"
    assert sessions.read(token, NOW + timedelta(hours=3)) is None  # vence em 2 horas
    body, _, signature = token.partition(".")
    assert sessions.read(body + "." + "0" * len(signature), NOW) is None
    assert sessions.read(body + "x." + signature, NOW) is None
    assert Sessions("chave-privada-b").read(token, NOW) is None  # outro servidor
    for junk in ("", ".", "abc", "a.b"):
        assert sessions.read(junk, NOW) is None


def test_limiter_blocks_after_five_failures_and_recovers():
    limiter = Limiter()
    for _ in range(5):
        assert not limiter.blocked("k", NOW)
        limiter.fail("k", NOW)
    assert limiter.blocked("k", NOW) and not limiter.blocked("outro", NOW)
    assert not limiter.blocked("k", NOW + timedelta(minutes=16))
    limiter.fail("k", NOW)
    limiter.reset("k")
    assert not limiter.blocked("k", NOW)


def test_same_email_is_case_insensitive_and_never_matches_empty():
    assert same_email(" Fin@Empresa.com ", "fin@empresa.com")
    assert not same_email("", "") and not same_email("a@b.com", "") and not same_email("a@b.com", "c@d.com")


# ---------------------------------- painel (API) ---------------------------------- #
@pytest.fixture
def shop(tmp_path):
    keys = lic.generate_keys()
    server = Shop(tmp_path, keys, site=True)
    yield server
    server.stop()


def buy(shop, email="fin@empresa.com"):
    order = shop.order(email=email)
    assert shop.paid(order).status_code == 200
    return shop.store.get_order(order["pedido"])["chave"]


def login(shop, key, email="fin@empresa.com"):
    return shop.post("/portal/entrar", json={"chave": key, "email": email})


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_site_and_api_are_served_together(shop):
    for path, marker in (("/", "SupAux"), ("/planos/", "Planos"), ("/conta/", "Minha conta"),
                         ("/manual/", "Manual"), ("/style.css", "--brand"), ("/app.js", "supaux_sessao"),
                         ("/config.js", "SUPAUX_SITE")):
        reply = httpx.get(shop.url + path, timeout=10)
        assert reply.status_code == 200 and marker in reply.text, path
    assert httpx.get(shop.url + "/favicon.ico", timeout=10).status_code == 200
    assert httpx.get(shop.url + "/v1/planos", timeout=10).json()["moeda"] == "BRL"  # a API vem primeiro
    assert httpx.get(shop.url + "/nao-existe", timeout=10).status_code == 404
    assert httpx.get(shop.url + "/portal/minha-licenca", timeout=10).status_code == 401  # API, não arquivo


def test_login_and_dashboard(shop):
    key = buy(shop)
    shop.store.record_activation(key, "ana", "pc1", "0.47.0", NOW)
    reply = login(shop, key.lower(), "  FIN@empresa.com ")
    assert reply.status_code == 200
    data = httpx.get(shop.url + "/portal/minha-licenca", headers=auth(reply.json()["token"]), timeout=10).json()
    assert data["chave"] == key and data["cliente"] == "Empresa X" and data["vagas"] == 3
    assert data["situacao"] == "ativa" and data["dias_restantes"] == 365
    assert data["analistas_ativos"] == ["ana"] and data["pagamento_disponivel"] is True
    assert [(o["tipo"], o["status"], o["valor"]) for o in data["pedidos"]] == [("nova", "pago", 1470.0)]
    assert "valor_centavos" not in data["pedidos"][0]


def test_wrong_credentials_are_indistinguishable(shop):
    key = buy(shop)
    wrong_email = login(shop, key, "outra@pessoa.com")
    wrong_key = login(shop, "SUPX-AAAA-BBBB-CCCC")
    assert wrong_email.status_code == wrong_key.status_code == 401
    assert wrong_email.json() == wrong_key.json()  # não revela se a chave existe


def test_license_without_registered_email_cannot_log_in(shop):
    key = shop.store.create("Sem e-mail", "equipe", 1, NOW.date() + timedelta(days=30))["chave"]
    assert login(shop, key, "").status_code in (401, 422)
    assert login(shop, key, "qualquer@x.com").status_code == 401


def test_brute_force_is_limited_and_success_resets(shop):
    key = buy(shop)
    for _ in range(4):
        assert login(shop, key, "x@y.com").status_code == 401
    assert login(shop, key).status_code == 200  # acertou antes do limite: zera a contagem
    for _ in range(5):
        assert login(shop, key, "x@y.com").status_code == 401
    assert login(shop, key, "x@y.com").status_code == 429
    assert login(shop, key).status_code == 429  # bloqueado mesmo com os dados certos
    shop.clock[0] = NOW + timedelta(minutes=16)
    assert login(shop, key).status_code == 200


def test_session_is_required_bound_to_one_license_and_expires(shop):
    first = buy(shop, "um@empresa.com")
    second = buy(shop, "dois@empresa.com")
    token = login(shop, first, "um@empresa.com").json()["token"]
    mine = httpx.get(shop.url + "/portal/minha-licenca", headers=auth(token), timeout=10).json()
    assert mine["chave"] == first != second  # não existe parâmetro para olhar a licença de outro
    for headers in ({}, auth("lixo"), auth(token + "x")):
        assert httpx.get(shop.url + "/portal/minha-licenca", headers=headers, timeout=10).status_code == 401
    shop.clock[0] = NOW + timedelta(hours=3)
    assert httpx.get(shop.url + "/portal/minha-licenca", headers=auth(token), timeout=10).status_code == 401


def test_renew_from_dashboard_pays_only_for_own_license(shop):
    key = buy(shop)
    token = login(shop, key).json()["token"]
    reply = shop.post("/portal/renovar", headers=auth(token), json={"periodo": "mensal", "vagas": 2})
    assert reply.status_code == 200 and reply.json()["valor"] == 98.0 and reply.json()["link"].startswith("https://mp.test/")
    order = shop.store.get_order(reply.json()["pedido"])
    assert order["tipo"] == "renovacao" and order["chave"] == key and order["vagas"] == 2
    assert shop.post("/portal/renovar", headers=auth(token), json={"periodo": "semanal"}).status_code == 422
    assert shop.post("/portal/renovar", json={"periodo": "mensal"}).status_code == 401
    shop.paid(reply.json(), "2002")
    assert shop.store.get(key)["vagas"] == 2


def test_license_file_download_is_signed_and_takes_no_seat(shop):
    key = buy(shop)
    token = login(shop, key).json()["token"]
    reply = httpx.get(shop.url + "/portal/licenca.json", headers=auth(token), timeout=10)
    assert reply.status_code == 200
    data = lic.verify(reply.json(), shop.keys[1])
    assert data["chave"] == key and data["vagas"] == 3 and data["cliente"] == "Empresa X"
    assert shop.store.active_analysts(key, NOW) == set()  # baixar o arquivo não ocupa vaga
    shop.store.update(key, situacao="suspensa")
    assert httpx.get(shop.url + "/portal/licenca.json", headers=auth(token), timeout=10).status_code == 403


def test_dashboard_shows_suspended_and_hides_failed_orders(shop):
    key = buy(shop)
    shop.store.update(key, situacao="suspensa")
    shop.store.create_order({"id": "falho", "tipo": "renovacao", "chave": key, "plano": "equipe",
                             "vagas": 1, "periodo": "mensal", "valor_centavos": 100}, NOW)
    shop.store.set_order_status("falho", "falhou")
    token = login(shop, key).json()["token"]
    data = httpx.get(shop.url + "/portal/minha-licenca", headers=auth(token), timeout=10).json()
    assert data["situacao"] == "suspensa" and [o["status"] for o in data["pedidos"]] == ["pago"]


def test_portal_works_without_payment_configured(tmp_path):
    from servidor_licencas.app import create_app
    from servidor_licencas.store import Store
    from tests.test_round46 import serve

    keys = lic.generate_keys()
    store = Store(tmp_path / "x.db")
    key = store.create("Cliente", "equipe", 2, NOW.date() + timedelta(days=100), email="a@b.com")["chave"]
    server, thread, url = serve(create_app(store, keys[0], "adm"))
    try:
        token = httpx.post(url + "/portal/entrar", json={"chave": key, "email": "a@b.com"}, timeout=10).json()["token"]
        data = httpx.get(url + "/portal/minha-licenca", headers=auth(token), timeout=10).json()
        assert data["pagamento_disponivel"] is False
        assert httpx.post(url + "/portal/renovar", headers=auth(token), json={"periodo": "anual"}, timeout=10).status_code == 503
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_entrypoint_serves_the_site(tmp_path):
    from servidor_licencas.__main__ import build_from_env

    app = build_from_env({"LICENCAS_CHAVE_PRIVADA": lic.generate_keys()[0],
                          "LICENCAS_BANCO": str(tmp_path / "x.db")})
    assert any(getattr(r, "path", "") == "/portal/entrar" for r in app.routes)
    assert any(getattr(r, "name", "") == "site" for r in app.routes)  # a pasta site/ está montada


def test_docs_describe_the_site():
    readme = (ROOT / "servidor_licencas" / "README.md").read_text(encoding="utf-8")
    for needle in ("site/", "LICENCAS_PASTA_SITE", "/conta/", "gerar_site.py", "config.js"):
        assert needle in readme, needle
    assert "gerar_site.py" in (ROOT / "README.md").read_text(encoding="utf-8")
