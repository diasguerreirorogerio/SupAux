"""Pagamento pelo Mercado Pago: pedidos, webhook assinado, liberação/renovação/estorno da licença."""
import hashlib
import hmac
import sys
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")
import httpx  # noqa: E402
import uvicorn  # noqa: E402
from fastapi import FastAPI, Header, HTTPException  # noqa: E402

import core.agent as agent_mod  # noqa: E402
import core.license_key as license_key  # noqa: E402
from core import license as lic  # noqa: E402
from core.config import AppSettings  # noqa: E402
from servidor_licencas.app import create_app  # noqa: E402
from servidor_licencas.billing import Billing, add_months, load_prices  # noqa: E402
from servidor_licencas.mercadopago import MercadoPago  # noqa: E402
from servidor_licencas.store import Store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
NOW = datetime(2026, 10, 2, 10, 0)
ADMIN = "admin-secreto"
WEBHOOK_SECRET = "segredo-do-webhook"
MP_TOKEN = "APP_USR-token-de-teste"
PRICES = {"equipe": {"mensal": 4900, "anual": 49000}, "empresa": {"mensal": 9900, "anual": 99000}}


def serve(app):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    return server, thread, f"http://127.0.0.1:{port}"


class FakeMercadoPago:
    """Imita só o que o servidor usa da API do Mercado Pago (preferências e pagamentos)."""

    def __init__(self):
        self.preferences: list[dict] = []
        self.payments: dict[str, dict] = {}
        self.fail_preferences = False
        self.fail_payments = False
        app = FastAPI()

        @app.post("/checkout/preferences")
        def preference(body: dict, authorization: str = Header(default="")):
            if authorization != f"Bearer {MP_TOKEN}":
                raise HTTPException(401, "token")
            if self.fail_preferences:
                raise HTTPException(500, "fora do ar")
            self.preferences.append(body)
            number = len(self.preferences)
            return {"id": f"pref-{number}", "init_point": f"https://mp.test/pagar/{number}"}

        @app.get("/v1/payments/{payment_id}")
        def payment(payment_id: str, authorization: str = Header(default="")):
            if authorization != f"Bearer {MP_TOKEN}":
                raise HTTPException(401, "token")
            if self.fail_payments:
                raise HTTPException(500, "fora do ar")
            if payment_id not in self.payments:
                raise HTTPException(404, "não existe")
            return self.payments[payment_id]

        self.server, self.thread, self.url = serve(app)

    def pay(self, payment_id, order_id, cents, status="approved", currency="BRL"):
        self.payments[payment_id] = {"id": int(payment_id), "status": status,
                                     "transaction_amount": cents / 100, "currency_id": currency,
                                     "external_reference": order_id}

    def stop(self):
        self.server.should_exit = True
        self.thread.join(timeout=10)


class Shop:
    def __init__(self, tmp_path, keys, site=False):
        self.keys = keys
        self.mp = FakeMercadoPago()
        self.store = Store(tmp_path / "licencas.db")
        gateway = MercadoPago(MP_TOKEN, WEBHOOK_SECRET, self.mp.url)
        self.billing = Billing(self.store, gateway, PRICES, "https://licencas.exemplo.com",
                               "https://site.exemplo.com/retorno")
        self.clock = [NOW]
        extra = {"site_dir": ROOT / "site", "manual_dir": ROOT / "docs" / "manual"} if site else {}
        app = create_app(self.store, keys[0], ADMIN, lambda: self.clock[0], self.billing, **extra)
        self.server, self.thread, self.url = serve(app)

    def stop(self):
        self.server.should_exit = True
        self.thread.join(timeout=10)
        self.mp.stop()

    def post(self, path, **kwargs):
        return httpx.post(self.url + path, timeout=10, **kwargs)

    def order(self, plan="equipe", seats=3, period="anual", email="fin@empresa.com"):
        reply = self.post("/v1/pedidos", json={"cliente": "Empresa X", "email": email,
                                               "plano": plan, "vagas": seats, "periodo": period})
        assert reply.status_code == 200, reply.text
        return reply.json()

    def webhook(self, payment_id, secret=WEBHOOK_SECRET, signed_id=None, kind="payment"):
        ts, rid = "1700000000", "req-123"
        manifest = f"id:{signed_id or payment_id};request-id:{rid};ts:{ts};"
        signature = hmac.new(secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()
        return self.post("/webhooks/mercadopago", params={"data.id": payment_id, "type": kind},
                         headers={"x-signature": f"ts={ts},v1={signature}", "x-request-id": rid},
                         json={"action": "payment.updated", "type": kind, "data": {"id": payment_id}})

    def paid(self, order, payment_id="1001", **kwargs):
        self.mp.pay(payment_id, order["pedido"], round(order["valor"] * 100), **kwargs)
        return self.webhook(payment_id)


@pytest.fixture(scope="module")
def keys():
    return lic.generate_keys()


@pytest.fixture
def shop(tmp_path, keys):
    server = Shop(tmp_path, keys)
    yield server
    server.stop()


# ------------------------------- preços e datas ------------------------------- #
def test_load_prices(tmp_path):
    f = tmp_path / "precos.json"
    f.write_text('{"planos": {"equipe": {"mensal": 49.9, "anual": 499}}}', encoding="utf-8")
    assert load_prices(f) == {"equipe": {"mensal": 4990, "anual": 49900}}
    for bad in ('{"planos": {"ouro": {"mensal": 1}}}', '{"planos": {"teste": {"mensal": 1}}}',
                '{"planos": {"equipe": {"semanal": 1}}}', '{"planos": {"equipe": {"mensal": 0}}}',
                '{"planos": {}}'):
        f.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError):
            load_prices(f)
    assert load_prices(ROOT / "servidor_licencas" / "precos.exemplo.json")  # o exemplo é válido


def test_add_months():
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2028, 1, 31), 1) == date(2028, 2, 29)
    assert add_months(date(2026, 10, 2), 12) == date(2027, 10, 2)
    assert add_months(date(2026, 12, 15), 1) == date(2027, 1, 15)


# ----------------------------------- catálogo ---------------------------------- #
def test_sales_disabled_without_billing(tmp_path, keys):
    server, thread, url = serve(create_app(Store(tmp_path / "x.db"), keys[0], ADMIN))
    try:
        assert httpx.get(url + "/v1/planos", timeout=10).status_code == 503
        assert httpx.post(url + "/webhooks/mercadopago", timeout=10).status_code == 503
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_catalog_and_validation(shop):
    plans = httpx.get(shop.url + "/v1/planos", timeout=10).json()
    assert plans["moeda"] == "BRL" and plans["planos"]["equipe"] == {"mensal": 49.0, "anual": 490.0}
    base = {"cliente": "X", "email": "a@b.com", "plano": "equipe", "vagas": 2, "periodo": "anual"}
    for patch in ({"plano": "ouro"}, {"plano": "teste"}, {"periodo": "semanal"}, {"vagas": 0},
                  {"email": ""}, {"cliente": ""}):
        assert shop.post("/v1/pedidos", json={**base, **patch}).status_code == 422, patch
    assert shop.mp.preferences == []  # nada chegou ao Mercado Pago


# ------------------------------- compra de licença ----------------------------- #
def test_purchase_flow_end_to_end(shop, keys):
    order = shop.order(seats=3, period="anual")
    assert order["valor"] == 1470.0 and order["link"] == "https://mp.test/pagar/1"
    pref = shop.mp.preferences[0]
    assert pref["external_reference"] == order["pedido"]
    assert pref["items"][0]["unit_price"] == 1470.0 and pref["items"][0]["currency_id"] == "BRL"
    assert pref["notification_url"] == "https://licencas.exemplo.com/webhooks/mercadopago"
    assert pref["back_urls"]["success"] == f"https://site.exemplo.com/retorno?pedido={order['pedido']}"
    assert pref["payer"]["email"] == "fin@empresa.com"
    assert httpx.get(f"{shop.url}/v1/pedidos/{order['pedido']}", timeout=10).json()["status"] == "pendente"
    assert shop.store.list() == []  # sem pagamento, sem licença

    reply = shop.paid(order)
    assert reply.status_code == 200 and reply.json()["resultado"] == "licença liberada"
    view = httpx.get(f"{shop.url}/v1/pedidos/{order['pedido']}", timeout=10).json()
    assert view["status"] == "pago" and view["chave"].startswith("SUPX-")
    assert view["validade"] == "2027-10-02"
    row = shop.store.get(view["chave"])
    assert row["vagas"] == 3 and row["plano"] == "equipe" and row["cliente"] == "Empresa X"
    activation = shop.post("/v1/licenca", json={"chave": view["chave"], "analista": "ana", "computador": "pc"})
    assert lic.verify(activation.json(), keys[1])["validade"] == "2027-10-02"


def test_duplicate_webhook_creates_one_license(shop):
    order = shop.order()
    shop.mp.pay("1001", order["pedido"], round(order["valor"] * 100))
    assert shop.webhook("1001").json()["resultado"] == "licença liberada"
    assert "já tratado" in shop.webhook("1001").json()["resultado"]
    shop.mp.pay("1002", order["pedido"], round(order["valor"] * 100))  # outro pagamento, mesmo pedido
    assert "já tratado" in shop.webhook("1002").json()["resultado"]
    assert len(shop.store.list()) == 1


def test_pending_and_rejected_payments_do_not_release(shop):
    order = shop.order()
    cents = round(order["valor"] * 100)
    shop.mp.pay("1", order["pedido"], cents, status="pending")
    assert "aguardando" in shop.webhook("1").json()["resultado"]
    shop.mp.pay("2", order["pedido"], cents, status="rejected")
    assert "aguardando" in shop.webhook("2").json()["resultado"]
    shop.mp.pay("3", order["pedido"], cents - 100)  # valor menor que o pedido
    assert "recusado" in shop.webhook("3").json()["resultado"]
    shop.mp.pay("4", order["pedido"], cents, currency="USD")
    assert "recusado" in shop.webhook("4").json()["resultado"]
    assert shop.store.list() == [] and shop.store.get_order(order["pedido"])["status"] == "pendente"
    assert shop.webhook("1", kind="merchant_order").json()["resultado"].startswith("ignorado")
    shop.mp.pay("5", "pedido-de-outro-sistema", 100)
    assert "sem pedido nosso" in shop.webhook("5").json()["resultado"]


# ---------------------------------- segurança --------------------------------- #
def test_webhook_signature_is_required(shop):
    order = shop.order()
    shop.mp.pay("1001", order["pedido"], round(order["valor"] * 100))
    assert shop.webhook("1001", secret="outro-segredo").status_code == 401
    assert shop.webhook("1001", signed_id="9999").status_code == 401  # assinada para outro pagamento
    unsigned = shop.post("/webhooks/mercadopago", params={"data.id": "1001", "type": "payment"})
    assert unsigned.status_code == 401
    garbage = shop.post("/webhooks/mercadopago", params={"data.id": "1001", "type": "payment"},
                        headers={"x-signature": "lixo", "x-request-id": "r"})
    assert garbage.status_code == 401
    assert shop.store.list() == []  # nada liberado sem assinatura válida


def test_gateway_without_secret_rejects_every_webhook(tmp_path, keys):
    gateway = MercadoPago(MP_TOKEN, "", "http://127.0.0.1:9")
    assert not gateway.verify_signature("ts=1,v1=abc", "r", "1")
    assert not gateway.verify_signature("", "r", "1")


def test_webhook_body_is_never_trusted_for_amount(shop):
    order = shop.order()
    shop.mp.pay("1001", order["pedido"], 1)  # a API diz R$ 0,01; o corpo do aviso não importa
    reply = shop.post("/webhooks/mercadopago", params={"data.id": "1001", "type": "payment"},
                      headers=_sign("1001"), json={"data": {"id": "1001"}, "status": "approved",
                                                   "transaction_amount": order["valor"]})
    assert "recusado" in reply.json()["resultado"] and shop.store.list() == []


def _sign(payment_id):
    ts, rid = "1700000000", "r1"
    sig = hmac.new(WEBHOOK_SECRET.encode(), f"id:{payment_id};request-id:{rid};ts:{ts};".encode(),
                   hashlib.sha256).hexdigest()
    return {"x-signature": f"ts={ts},v1={sig}", "x-request-id": rid}


def test_admin_orders_need_token(shop):
    shop.order()
    assert httpx.get(shop.url + "/admin/pedidos", timeout=10).status_code == 401
    rows = httpx.get(shop.url + "/admin/pedidos", headers={"Authorization": f"Bearer {ADMIN}"}, timeout=10).json()
    assert len(rows) == 1 and rows[0]["status"] == "pendente"


# ------------------------------------ renovação -------------------------------- #
def renew_body(key, period="anual", seats=None):
    body = {"chave": key, "periodo": period}
    if seats:
        body["vagas"] = seats
    return body


def test_renewal_adds_to_remaining_time(shop):
    key = shop.store.create("Empresa X", "equipe", 2, NOW.date() + timedelta(days=10))["chave"]
    reply = shop.post("/v1/pedidos/renovar", json=renew_body(key, "mensal"))
    order = reply.json()
    assert reply.status_code == 200 and order["valor"] == 98.0  # 2 analistas x R$ 49
    assert shop.paid(order).json()["resultado"] == "licença liberada"
    assert shop.store.get(key)["validade"] == add_months(NOW.date() + timedelta(days=10), 1).isoformat()
    view = httpx.get(f"{shop.url}/v1/pedidos/{order['pedido']}", timeout=10).json()
    assert view["chave"] == key and view["status"] == "pago"


def test_renewal_of_expired_license_counts_from_today_and_can_change_seats(shop):
    key = shop.store.create("Empresa X", "equipe", 2, NOW.date() - timedelta(days=90))["chave"]
    order = shop.post("/v1/pedidos/renovar", json=renew_body(key, "anual", seats=5)).json()
    assert order["valor"] == 2450.0
    shop.paid(order)
    row = shop.store.get(key)
    assert row["validade"] == "2027-10-02" and row["vagas"] == 5 and row["situacao"] == "ativa"


def test_renewal_revives_suspended_license_and_rejects_bad_requests(shop):
    key = shop.store.create("X", "equipe", 1, NOW.date() + timedelta(days=5))["chave"]
    shop.store.update(key, situacao="suspensa")
    shop.paid(shop.post("/v1/pedidos/renovar", json=renew_body(key)).json())
    assert shop.store.get(key)["situacao"] == "ativa"
    assert shop.post("/v1/pedidos/renovar", json=renew_body("SUPX-AAAA-BBBB-CCCC")).status_code == 404
    assert shop.post("/v1/pedidos/renovar", json=renew_body(key, "semanal")).status_code == 422
    trial = shop.store.create("T", "teste", 1, NOW.date() + timedelta(days=5))["chave"]
    assert shop.post("/v1/pedidos/renovar", json=renew_body(trial)).status_code == 422  # plano não vendável


# -------------------------------------- estorno -------------------------------- #
def test_refund_suspends_license(shop):
    order = shop.order()
    shop.paid(order, "1001")
    key = shop.store.get_order(order["pedido"])["chave"]
    assert shop.post("/v1/licenca", json={"chave": key, "analista": "a", "computador": "p"}).status_code == 200
    shop.mp.pay("7777", order["pedido"], round(order["valor"] * 100), status="refunded")
    assert "suspensa" not in shop.webhook("7777").json()["resultado"]  # outro pagamento: não é o que pagou
    assert shop.store.get(key)["situacao"] == "ativa"
    shop.mp.pay("1001", order["pedido"], round(order["valor"] * 100), status="charged_back")
    assert "suspensa" in shop.webhook("1001").json()["resultado"]
    assert shop.store.get(key)["situacao"] == "suspensa"
    assert shop.store.get_order(order["pedido"])["status"] == "reembolsado"
    assert shop.post("/v1/licenca", json={"chave": key, "analista": "a", "computador": "p"}).status_code == 403


# -------------------------------- Mercado Pago fora do ar ---------------------- #
def test_gateway_down_when_creating_payment(shop):
    shop.mp.fail_preferences = True
    reply = shop.post("/v1/pedidos", json={"cliente": "X", "email": "a@b.com", "plano": "equipe",
                                           "vagas": 1, "periodo": "mensal"})
    assert reply.status_code == 502
    assert [o["status"] for o in shop.store.list_orders()] == ["falhou"]


def test_webhook_retried_when_gateway_down(shop):
    order = shop.order()
    shop.mp.pay("1001", order["pedido"], round(order["valor"] * 100))
    shop.mp.fail_payments = True
    assert shop.webhook("1001").status_code == 502  # o Mercado Pago tenta de novo
    assert shop.store.list() == []
    shop.mp.fail_payments = False
    assert shop.webhook("1001").json()["resultado"] == "licença liberada"


def test_wrong_token_is_reported_as_gateway_error(tmp_path, keys):
    shop = Shop(tmp_path, keys)
    try:
        shop.billing.gateway.access_token = "token-errado"
        reply = shop.post("/v1/pedidos", json={"cliente": "X", "email": "a@b.com", "plano": "equipe",
                                               "vagas": 1, "periodo": "mensal"})
        assert reply.status_code == 502
    finally:
        shop.stop()


# ------------------------------ comandos no SupAux ----------------------------- #
@pytest.fixture
def app_env(shop, keys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(license_key, "PUBLIC_KEY", keys[1])
    monkeypatch.setenv("SUPAUX_SERVIDOR_LICENCAS", shop.url)
    monkeypatch.setenv("SUPAUX_USUARIO", "ana")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("SUPAUX_LICENCA", raising=False)
    return agent_mod.build_agent(AppSettings(save_history=False))


def test_agent_renew_pay_and_refresh(shop, app_env):
    key = shop.store.create("Empresa X", "equipe", 2, date.today() + timedelta(days=20))["chave"]
    assert "Licença ativada" in app_env.invoke(f"/licenca ativar {key}")
    reply = app_env.invoke("/licenca renovar mensal")
    assert "R$ 98.00" in reply and "https://mp.test/pagar/1" in reply and "/licenca atualizar" in reply
    order_id = shop.mp.preferences[0]["external_reference"]
    shop.clock[0] = datetime.now()
    shop.mp.pay("5001", order_id, 9800)
    assert shop.webhook("5001").json()["resultado"] == "licença liberada"
    assert "Licença atualizada" in app_env.invoke("/licenca atualizar")
    expected = add_months(date.today() + timedelta(days=20), 1)
    assert f"{expected:%d/%m/%Y}" in app_env.invoke("/licenca")


def test_agent_renew_errors(app_env, tmp_path):
    assert "não há licença ativada por chave" in app_env.invoke("/licenca renovar")
    assert "não há licença ativada por chave" in app_env.invoke("/licenca atualizar")


def test_agent_renew_in_free_build(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "versão livre" in agent.invoke("/licenca renovar")


# ----------------------------------- implantação ------------------------------ #
def test_server_entrypoint_with_payment(tmp_path, keys):
    from servidor_licencas.__main__ import build_from_env

    prices = tmp_path / "precos.json"
    prices.write_text('{"planos": {"equipe": {"anual": 100}}}', encoding="utf-8")
    base = {"LICENCAS_CHAVE_PRIVADA": keys[0], "LICENCAS_BANCO": str(tmp_path / "x.db"),
            "LICENCAS_TOKEN_ADMIN": "t"}
    assert build_from_env(base).title.startswith("Servidor")  # sem pagamento: continua subindo
    with pytest.raises(SystemExit):
        build_from_env({**base, "MERCADOPAGO_ACCESS_TOKEN": "tk"})  # falta preço, URL e segredo
    full = {**base, "MERCADOPAGO_ACCESS_TOKEN": "tk", "MERCADOPAGO_WEBHOOK_SECRET": "s",
            "LICENCAS_ARQUIVO_PRECOS": str(prices), "LICENCAS_URL_PUBLICA": "https://l.exemplo.com"}
    app = build_from_env(full)
    assert any(r.path == "/webhooks/mercadopago" for r in app.routes)


def test_docs_cover_payment():
    readme = (ROOT / "servidor_licencas" / "README.md").read_text(encoding="utf-8")
    for needle in ("MERCADOPAGO_ACCESS_TOKEN", "MERCADOPAGO_WEBHOOK_SECRET", "LICENCAS_URL_PUBLICA",
                   "LICENCAS_ARQUIVO_PRECOS", "/webhooks/mercadopago", "/v1/pedidos", "precos.exemplo.json"):
        assert needle in readme, needle
    for doc in ("README.md", "docs/IMPLANTACAO.md", "docs/manual/index.html"):
        assert "/licenca renovar" in (ROOT / doc).read_text(encoding="utf-8"), doc
