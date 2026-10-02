"""Pedidos e pagamento: preços, criação do link de pagamento e liberação da licença.

Fluxo:  pedido (pendente) -> link do Mercado Pago -> cliente paga -> webhook -> o servidor
consulta o pagamento na API, confere valor e pedido e só então cria/estende a licença.
Preços: arquivo JSON do fornecedor (veja `precos.exemplo.json`), por analista e por período.
"""
from __future__ import annotations

import calendar
import json
import uuid
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from core import license as licensing
from servidor_licencas.mercadopago import GatewayError, MercadoPago
from servidor_licencas.store import Store, normalize_key

PERIODS = {"mensal": 1, "anual": 12}
BAD_STATUSES = {"refunded", "charged_back", "cancelled"}  # depois de aprovado: estorno/disputa


class BillingError(ValueError):
    """Pedido inválido (plano, período, vagas, chave)."""


def add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def load_prices(path: str | Path) -> dict[str, dict[str, int]]:
    """{plano: {periodo: centavos por analista}} a partir do JSON do fornecedor."""
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    prices: dict[str, dict[str, int]] = {}
    for plan, periods in raw.get("planos", {}).items():
        if plan not in licensing.PLANS or plan == "teste":
            raise ValueError(f"plano não vendável no arquivo de preços: {plan}")
        prices[plan] = {}
        for period, value in periods.items():
            if period not in PERIODS:
                raise ValueError(f"período desconhecido em {plan}: {period} (use mensal/anual)")
            cents = int((Decimal(str(value)) * 100).to_integral_value())
            if cents <= 0:
                raise ValueError(f"preço inválido em {plan}/{period}")
            prices[plan][period] = cents
    if not prices:
        raise ValueError("o arquivo de preços não tem nenhum plano")
    return prices


class Billing:
    def __init__(self, store: Store, gateway: MercadoPago, prices: dict[str, dict[str, int]],
                 public_url: str, site_url: str = ""):
        self.store, self.gateway, self.prices = store, gateway, prices
        self.public_url, self.site_url = public_url.rstrip("/"), site_url

    # ------------------------------ catálogo ------------------------------ #
    def catalog(self) -> dict:
        return {"moeda": "BRL", "planos": {
            plan: {period: cents / 100 for period, cents in periods.items()}
            for plan, periods in self.prices.items()}, "unidade": "por analista, por período"}

    def _amount(self, plan: str, period: str, seats: int) -> int:
        if plan not in self.prices:
            raise BillingError(f"plano indisponível: {plan}")
        if period not in self.prices[plan]:
            raise BillingError(f"período indisponível para {plan}: {period}")
        if seats < 1:
            raise BillingError("informe pelo menos 1 analista")
        return self.prices[plan][period] * seats

    # ------------------------------ pedidos ------------------------------- #
    def _open(self, order: dict, title: str, now: datetime) -> dict:
        order = {**order, "id": uuid.uuid4().hex}
        self.store.create_order(order, now)
        try:
            preference = self.gateway.create_preference(
                title, order["valor_centavos"], order["id"],
                f"{self.public_url}/webhooks/mercadopago", self.site_url, order.get("email", ""))
        except GatewayError:
            self.store.set_order_status(order["id"], "falhou")
            raise
        self.store.set_preference(order["id"], preference["id"])
        return {"pedido": order["id"], "valor": order["valor_centavos"] / 100,
                "link": preference["link"]}

    def new_order(self, customer: str, email: str, plan: str, seats: int, period: str,
                  now: datetime) -> dict:
        amount = self._amount(plan, period, seats)
        return self._open({"tipo": "nova", "cliente": customer, "email": email, "plano": plan,
                           "vagas": seats, "periodo": period, "valor_centavos": amount},
                          f"SupAux {licensing.PLANS[plan]} — {seats} analista(s), {period}", now)

    def renewal_order(self, key: str, period: str, seats: int | None, now: datetime) -> dict:
        row = self.store.get(key)
        if row is None:
            raise BillingError("chave de licença desconhecida")
        seats = seats or row["vagas"]
        if row["plano"] not in self.prices:
            raise BillingError(f"o plano {row['plano']} não está à venda; fale com o fornecedor")
        amount = self._amount(row["plano"], period, seats)
        return self._open({"tipo": "renovacao", "chave": row["chave"], "cliente": row["cliente"],
                           "email": row["email"], "plano": row["plano"], "vagas": seats,
                           "periodo": period, "valor_centavos": amount},
                          f"SupAux {licensing.PLANS[row['plano']]} — renovação, {seats} "
                          f"analista(s), {period}", now)

    def order_view(self, order_id: str) -> dict | None:
        order = self.store.get_order(order_id)
        if order is None:
            return None
        view = {"pedido": order["id"], "status": order["status"], "tipo": order["tipo"],
                "valor": order["valor_centavos"] / 100}
        if order["status"] == "pago":
            license_row = self.store.get(order["chave"])
            view.update(chave=order["chave"],
                        validade=license_row["validade"] if license_row else "")
        return view

    # ------------------------------ webhook ------------------------------- #
    def handle_payment(self, payment_id: str, now: datetime) -> str:
        """Trata um aviso de pagamento. Devolve o que aconteceu (para o log/testes).

        Levanta GatewayError se o Mercado Pago não respondeu (o webhook então devolve erro e o
        Mercado Pago tenta de novo)."""
        payment = self.gateway.get_payment(payment_id)  # nunca confia no corpo do aviso
        order = self.store.get_order(payment["order_id"]) if payment["order_id"] else None
        if order is None:
            return "ignorado: pagamento sem pedido nosso"
        if payment["status"] in BAD_STATUSES and order["status"] == "pago" \
                and order["pagamento"] == payment["id"]:
            self.store.update(order["chave"], situacao="suspensa")
            self.store.set_order_status(order["id"], "reembolsado")
            return "licença suspensa: pagamento estornado/contestado"
        if payment["status"] != "approved":
            return f"aguardando: pagamento {payment['status'] or 'sem status'}"
        if payment["currency"] != "BRL" or payment["amount_cents"] != order["valor_centavos"]:
            return "recusado: valor ou moeda diferente do pedido"
        if order["status"] != "pendente":
            return "ignorado: pedido já tratado"
        today = now.date()
        base = today
        if order["tipo"] == "renovacao":
            current = self.store.get(order["chave"])
            if current:
                base = max(today, date.fromisoformat(current["validade"]))  # não perde dias já pagos
        expires = add_months(base, PERIODS[order["periodo"]])
        done = self.store.fulfill_order(order["id"], payment["id"], expires, now)
        return "licença liberada" if done else "ignorado: pedido já tratado"


def normalize(key: str) -> str:
    return normalize_key(key)
