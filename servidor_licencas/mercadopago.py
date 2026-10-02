"""Cliente do Mercado Pago (Checkout Pro) usado pelo servidor de licenças.

Três operações, só com a biblioteca padrão:
  * `create_preference`: cria o link de pagamento (Pix, boleto e cartão ficam por conta do
    Checkout Pro) e devolve o endereço para o cliente pagar;
  * `get_payment`: consulta o pagamento DIRETO na API com o nosso token (o aviso do webhook nunca
    é confiado: ele só diz "olhe o pagamento N");
  * `verify_signature`: confere a assinatura `x-signature` do webhook (HMAC-SHA256).
`base_url` é configurável para testar contra um servidor de mentira.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import urllib.error
import urllib.request

API = "https://api.mercadopago.com"


class GatewayError(RuntimeError):
    """O Mercado Pago não respondeu ou recusou o pedido."""


class MercadoPago:
    def __init__(self, access_token: str, webhook_secret: str = "", base_url: str = API,
                 timeout: float = 15.0):
        self.access_token = access_token
        self.webhook_secret = webhook_secret
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            self.base_url + path, data=data, method=method,
            headers={"Authorization": f"Bearer {self.access_token}",
                     "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise GatewayError(f"Mercado Pago recusou ({exc.code}) em {path}") from exc
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise GatewayError(f"não consegui falar com o Mercado Pago ({path})") from exc

    def create_preference(self, title: str, amount_cents: int, order_id: str,
                          notification_url: str, back_url: str, payer_email: str = "") -> dict:
        """Devolve {'id', 'link'}. `external_reference` é o nosso número do pedido."""
        body = {
            "items": [{"title": title, "quantity": 1, "currency_id": "BRL",
                       "unit_price": round(amount_cents / 100, 2)}],
            "external_reference": order_id,
            "notification_url": notification_url,
            "statement_descriptor": "SUPAUX",
        }
        if back_url:
            sep = "&" if "?" in back_url else "?"
            target = f"{back_url}{sep}pedido={order_id}"
            body["back_urls"] = {"success": target, "pending": target, "failure": target}
            body["auto_return"] = "approved"
        if payer_email:
            body["payer"] = {"email": payer_email}
        reply = self._call("POST", "/checkout/preferences", body)
        link = reply.get("init_point")
        if not reply.get("id") or not link:
            raise GatewayError("resposta do Mercado Pago sem link de pagamento")
        return {"id": str(reply["id"]), "link": link}

    def get_payment(self, payment_id: str) -> dict:
        """Dados do pagamento: status, valor, moeda e a nossa referência do pedido."""
        reply = self._call("GET", f"/v1/payments/{payment_id}")
        return {"id": str(reply.get("id", payment_id)),
                "status": str(reply.get("status", "")),
                "amount_cents": round(float(reply.get("transaction_amount", 0)) * 100),
                "currency": str(reply.get("currency_id", "")),
                "order_id": str(reply.get("external_reference") or "")}

    def verify_signature(self, signature: str, request_id: str, data_id: str) -> bool:
        """`x-signature: ts=...,v1=...` sobre `id:<data.id>;request-id:<x-request-id>;ts:<ts>;`."""
        if not self.webhook_secret or not signature:
            return False
        parts = dict(part.strip().split("=", 1) for part in signature.split(",") if "=" in part)
        ts, received = parts.get("ts", ""), parts.get("v1", "")
        if not ts or not received:
            return False
        manifest = f"id:{data_id.lower()};request-id:{request_id};ts:{ts};"
        expected = hmac.new(self.webhook_secret.encode(), manifest.encode(),
                            hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, received)
