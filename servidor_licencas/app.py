"""API do servidor de licenças.

Clientes (o SupAux):  POST /v1/licenca   {chave, analista, computador, versao}
    -> licença assinada (a mesma de `core/license.py`), usada na ativação e na renovação.
Fornecedor/pagamento: /admin/licencas...  (cabeçalho `Authorization: Bearer <token>`)
    criar, listar, renovar, suspender/reativar e mudar vagas. É o que o gateway de pagamento
    (fase 3) chama quando um pagamento é confirmado.

As vagas são por ANALISTA: quem usou a chave nos últimos 30 dias ocupa uma vaga, em quantos
computadores for. A mesma pessoa pode renovar sem ocupar outra vaga.
"""
from __future__ import annotations

import secrets
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from core import license as licensing
from servidor_licencas import dashboard, updates
from servidor_licencas.billing import Billing, BillingError
from servidor_licencas.portal import Limiter, Sessions, prune_recent, same_email
from servidor_licencas.mercadopago import GatewayError
from servidor_licencas.store import SEAT_WINDOW_DAYS, Store, normalize_key


MAX_TRIALS_PER_ADDRESS_PER_DAY = 10


class LicenseRequest(BaseModel):
    chave: str = Field(min_length=4, max_length=64)
    analista: str = Field(min_length=1, max_length=80)
    computador: str = Field(min_length=1, max_length=80)
    versao: str = Field(default="", max_length=20)


class TrialRequest(BaseModel):
    maquina: str = Field(min_length=16, max_length=128)
    analista: str = Field(min_length=1, max_length=80)
    computador: str = Field(min_length=1, max_length=80)
    email: str = Field(default="", max_length=200)
    versao: str = Field(default="", max_length=20)


class NewLicense(BaseModel):
    cliente: str = Field(min_length=1, max_length=120)
    plano: str
    vagas: int = Field(ge=1, le=100000)
    validade: date
    email: str = Field(default="", max_length=200)


class Renewal(BaseModel):
    validade: date


class OrderIn(BaseModel):
    cliente: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=200)
    plano: str
    vagas: int = Field(ge=1, le=100000)
    periodo: str


class RenewalIn(BaseModel):
    chave: str = Field(min_length=4, max_length=64)
    periodo: str
    vagas: int | None = Field(default=None, ge=1, le=100000)


class PortalLogin(BaseModel):
    chave: str = Field(min_length=4, max_length=64)
    email: str = Field(min_length=3, max_length=200)


class PortalRenewal(BaseModel):
    periodo: str
    vagas: int | None = Field(default=None, ge=1, le=100000)


class Seats(BaseModel):
    vagas: int = Field(ge=1, le=100000)


def create_app(store: Store, private_key: str, admin_token: str = "",
               now: Callable[[], datetime] = datetime.now,
               billing: Billing | None = None, site_dir: str | Path | None = None,
               manual_dir: str | Path | None = None,
               updates_dir: str | Path | None = None) -> FastAPI:
    app = FastAPI(title="Servidor de licenças do SupAux", docs_url=None, redoc_url=None)

    def admin(authorization: str = Header(default="")) -> None:
        if not admin_token:
            raise HTTPException(503, "administração desativada: defina o token de administrador")
        sent = authorization.removeprefix("Bearer ").strip()
        if not secrets.compare_digest(sent.encode(), admin_token.encode()):
            raise HTTPException(401, "token de administrador inválido")

    def existing(key: str) -> dict:
        row = store.get(key)
        if row is None:
            raise HTTPException(404, "chave de licença desconhecida")
        return row

    @app.get("/saude")
    def health() -> dict:
        return {"ok": True}

    @app.get("/v1/atualizacao")
    def latest_update() -> dict:
        manifest = updates.current(updates_dir) if updates_dir else None
        if manifest is None:
            raise HTTPException(404, "nenhuma versão publicada")
        return manifest

    @app.get("/v1/atualizacao/{name}")
    def update_file(name: str):
        manifest = updates.current(updates_dir) if updates_dir else None
        # só o arquivo do manifesto atual (nada de caminhos arbitrários)
        if manifest is None or name != manifest.get("dados", {}).get("arquivo"):
            raise HTTPException(404, "arquivo não publicado")
        return FileResponse(Path(updates_dir) / name, media_type="application/zip", filename=name)

    @app.post("/v1/licenca")
    def license_for(req: LicenseRequest) -> dict:
        row = existing(req.chave)
        moment = now()
        if row["situacao"] != "ativa":
            raise HTTPException(403, "esta licença está suspensa; fale com o fornecedor")
        expires = date.fromisoformat(row["validade"])
        if expires < moment.date():
            raise HTTPException(402, f"a licença venceu em {expires:%d/%m/%Y}; renove para ativar")
        analyst = req.analista.strip().lower()
        granted, in_use = store.claim_seat(row["chave"], analyst, req.computador.strip().lower(),
                                           req.versao, moment, row["vagas"])
        if not granted:
            raise HTTPException(409, f"todas as {row['vagas']} vaga(s) desta licença estão em uso "
                                f"nos últimos {SEAT_WINDOW_DAYS} dias ({', '.join(sorted(in_use))})")
        return licensing.issue(private_key, row["cliente"], row["plano"], row["vagas"], expires,
                               today=moment.date(), license_id=row["chave"], extra={"chave": row["chave"]})

    new_trials: dict[str, list[datetime]] = {}  # testes novos por endereço (limite diário)

    @app.post("/v1/teste")
    def trial(req: TrialRequest, request: Request) -> dict:
        """Teste grátis: uma licença assinada de 14 dias por computador (pedir de novo não prorroga)."""
        moment = now()
        machine = req.maquina.strip().lower()
        row = store.trial_for(machine)
        if row is None:
            who = request.client.host if request.client else ""
            recent = [t for t in new_trials.get(who, []) if moment - t < timedelta(days=1)]
            if len(recent) >= MAX_TRIALS_PER_ADDRESS_PER_DAY:
                raise HTTPException(429, "muitos testes pedidos deste endereço hoje; tente amanhã "
                                    "ou contrate um plano")
            prune_recent(new_trials, moment, timedelta(days=1))
            new_trials[who] = recent + [moment]
            row = store.create_trial(machine, req.analista.strip().lower(), req.computador.strip().lower(),
                                     req.email.strip(), moment.date(),
                                     moment.date() + timedelta(days=licensing.TRIAL_DAYS - 1))
        expires = date.fromisoformat(row["validade"])
        if expires < moment.date():
            raise HTTPException(402, f"o teste grátis deste computador terminou em {expires:%d/%m/%Y}; "
                                "contrate um plano para continuar")
        return licensing.issue(private_key, f"Teste ({row['analista']})", "teste", 1, expires,
                               today=moment.date(), license_id="TESTE-" + machine[:8],
                               extra={"teste": True})

    @app.get("/admin/resumo", dependencies=[Depends(admin)])
    def admin_summary() -> dict:
        return dashboard.summary(store, now())

    @app.get("/admin/testes", dependencies=[Depends(admin)])
    def trials() -> list[dict]:
        return store.list_trials()

    @app.post("/admin/licencas", dependencies=[Depends(admin)])
    def create(body: NewLicense) -> dict:
        if body.plano not in licensing.PLANS:
            raise HTTPException(422, f"plano desconhecido (use {', '.join(licensing.PLANS)})")
        return store.create(body.cliente, body.plano, body.vagas, body.validade, body.email, now())

    @app.get("/admin/licencas", dependencies=[Depends(admin)])
    def list_all() -> list[dict]:
        return store.list()

    @app.get("/admin/licencas/{key}", dependencies=[Depends(admin)])
    def detail(key: str) -> dict:
        row = existing(key)
        return {**row, "ativos": sorted(store.active_analysts(row["chave"], now())),
                "ativacoes": store.activations(row["chave"])}

    @app.post("/admin/licencas/{key}/renovar", dependencies=[Depends(admin)])
    def renew(key: str, body: Renewal) -> dict:
        row = existing(key)
        current = date.fromisoformat(row["validade"])
        if body.validade <= current and row["situacao"] == "ativa":
            raise HTTPException(422, f"a nova validade precisa ser depois de {current:%d/%m/%Y}")
        return store.update(row["chave"], validade=body.validade.isoformat(), situacao="ativa")

    @app.post("/admin/licencas/{key}/suspender", dependencies=[Depends(admin)])
    def suspend(key: str) -> dict:
        return store.update(existing(key)["chave"], situacao="suspensa")

    @app.post("/admin/licencas/{key}/reativar", dependencies=[Depends(admin)])
    def reactivate(key: str) -> dict:
        return store.update(existing(key)["chave"], situacao="ativa")

    @app.post("/admin/licencas/{key}/vagas", dependencies=[Depends(admin)])
    def seats(key: str, body: Seats) -> dict:
        return store.update(existing(key)["chave"], vagas=body.vagas)

    # ------------------------------ pagamento (Mercado Pago) ------------------------------ #
    def sales() -> Billing:
        if billing is None:
            raise HTTPException(503, "vendas desativadas: pagamento não configurado no servidor")
        return billing

    @app.get("/v1/planos")
    def plans() -> dict:
        return sales().catalog()

    @app.post("/v1/pedidos")
    def new_order(body: OrderIn) -> dict:
        try:
            return sales().new_order(body.cliente.strip(), body.email.strip(), body.plano,
                                     body.vagas, body.periodo, now())
        except BillingError as exc:
            raise HTTPException(422, str(exc)) from exc
        except GatewayError as exc:
            raise HTTPException(502, "não foi possível criar o pagamento agora; tente de novo") from exc

    @app.post("/v1/pedidos/renovar")
    def renewal(body: RenewalIn) -> dict:
        try:
            return sales().renewal_order(body.chave, body.periodo, body.vagas, now())
        except BillingError as exc:
            raise HTTPException(404 if "desconhecida" in str(exc) else 422, str(exc)) from exc
        except GatewayError as exc:
            raise HTTPException(502, "não foi possível criar o pagamento agora; tente de novo") from exc

    @app.get("/v1/pedidos/{order_id}")
    def order_status(order_id: str) -> dict:
        view = sales().order_view(order_id)
        if view is None:
            raise HTTPException(404, "pedido desconhecido")
        return view

    @app.post("/webhooks/mercadopago")
    def mercadopago_webhook(request: Request, body: dict | None = Body(default=None),
                            data_id: str = Query(default="", alias="data.id"),
                            kind: str = Query(default="", alias="type")) -> dict:
        shop = sales()
        body = body if isinstance(body, dict) else {}
        payment_id = data_id or str((body.get("data") or {}).get("id", ""))
        kind = kind or str(body.get("type", ""))
        if not shop.gateway.verify_signature(request.headers.get("x-signature", ""),
                                             request.headers.get("x-request-id", ""),
                                             data_id or payment_id):
            raise HTTPException(401, "assinatura do webhook inválida")
        if kind != "payment" or not payment_id:
            return {"ok": True, "resultado": "ignorado: não é aviso de pagamento"}
        try:
            result = shop.handle_payment(payment_id, now())
        except GatewayError as exc:
            raise HTTPException(502, "não consegui consultar o pagamento; tente de novo") from exc
        return {"ok": True, "resultado": result}

    @app.get("/admin/pedidos", dependencies=[Depends(admin)])
    def orders() -> list[dict]:
        return store.list_orders()

    # ------------------------------ painel do cliente ------------------------------ #
    sessions, limiter = Sessions(private_key), Limiter()

    def customer(authorization: str = Header(default="")) -> dict:
        key = sessions.read(authorization.removeprefix("Bearer ").strip(), now())
        row = store.get(key) if key else None
        if row is None:
            raise HTTPException(401, "sessão inválida ou vencida; entre de novo")
        return row

    @app.post("/portal/entrar")
    def portal_login(body: PortalLogin, request: Request) -> dict:
        moment = now()
        who = f"{normalize_key(body.chave)}|{request.client.host if request.client else ''}"
        if limiter.blocked(who, moment):
            raise HTTPException(429, "muitas tentativas; espere 15 minutos e tente de novo")
        row = store.get(body.chave)
        if row is None or not same_email(row["email"], body.email):
            limiter.fail(who, moment)  # mesma resposta para chave errada e e-mail errado
            raise HTTPException(401, "chave ou e-mail incorretos")
        limiter.reset(who)
        return {"token": sessions.issue(row["chave"], moment), "horas": 2}

    @app.get("/portal/minha-licenca")
    def portal_license(row: dict = Depends(customer)) -> dict:
        moment = now()
        expires = date.fromisoformat(row["validade"])
        return {
            "chave": row["chave"], "cliente": row["cliente"], "plano": row["plano"],
            "vagas": row["vagas"], "validade": row["validade"], "situacao": row["situacao"],
            "dias_restantes": (expires - moment.date()).days,
            "analistas_ativos": sorted(store.active_analysts(row["chave"], moment)),
            "ativacoes": store.activations(row["chave"]),
            "pedidos": [{**{k: v for k, v in o.items() if k != "valor_centavos"},
                         "valor": o["valor_centavos"] / 100}
                        for o in store.orders_for_key(row["chave"])],
            "pagamento_disponivel": billing is not None and row["plano"] in billing.prices,
        }

    @app.post("/portal/renovar")
    def portal_renew(body: PortalRenewal, row: dict = Depends(customer)) -> dict:
        try:
            return sales().renewal_order(row["chave"], body.periodo, body.vagas, now())
        except BillingError as exc:
            raise HTTPException(422, str(exc)) from exc
        except GatewayError as exc:
            raise HTTPException(502, "não foi possível criar o pagamento agora; tente de novo") from exc

    @app.get("/portal/licenca.json")
    def portal_license_file(row: dict = Depends(customer)) -> dict:
        """Arquivo de licença assinado, para ativar offline ou pôr na pasta da equipe (não ocupa vaga)."""
        if row["situacao"] != "ativa":
            raise HTTPException(403, "esta licença está suspensa; fale com o fornecedor")
        expires = date.fromisoformat(row["validade"])
        return licensing.issue(private_key, row["cliente"], row["plano"], row["vagas"], expires,
                               today=now().date(), license_id=row["chave"],
                               extra={"chave": row["chave"]})

    app.state.normalize_key = normalize_key
    if site_dir and Path(site_dir).is_dir():  # o site e o painel saem do mesmo servidor
        from fastapi.staticfiles import StaticFiles

        if manual_dir and Path(manual_dir).is_dir():
            app.mount("/manual", StaticFiles(directory=str(manual_dir), html=True), name="manual")
        app.mount("/", StaticFiles(directory=str(site_dir), html=True), name="site")
    return app
