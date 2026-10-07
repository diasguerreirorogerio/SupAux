"""Rodada 61: painel do fornecedor (vendas, licenças, testes convertidos, vencimentos, versões)."""
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from core import license as lic  # noqa: E402
from servidor_licencas import dashboard  # noqa: E402
from servidor_licencas.app import create_app  # noqa: E402
from servidor_licencas.store import Store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 10, 7, 12, 0)
KEYS = lic.generate_keys()


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "l.db")
    yield s
    s.close()


def paid_order(store, oid, cents, when, tipo="nova", **extra):
    store.create_order({"id": oid, "tipo": tipo, "plano": "equipe", "vagas": 3, "periodo": "anual",
                        "valor_centavos": cents, "cliente": extra.get("cliente", "C"),
                        "email": extra.get("email", ""), "chave": extra.get("chave", "")}, when)
    return store.fulfill_order(oid, "pag-" + oid, (when + timedelta(days=365)).date(), when)


def build(store):
    soon = store.create("Padaria Sol", "equipe", 3, NOW.date() + timedelta(days=10), "sol@padaria.com", NOW)
    later = store.create("Mercado Lua", "profissional", 1, NOW.date() + timedelta(days=200), "", NOW)
    old = store.create("Antiga", "equipe", 2, NOW.date() - timedelta(days=5), "", NOW)
    off = store.create("Suspensa", "equipe", 2, NOW.date() + timedelta(days=90), "", NOW)
    store.update(off["chave"], situacao="suspensa")
    # 4 analistas na licença de 3 vagas (um com ativação antiga, fora da janela), 1 na outra
    for name, days_ago, version in [("ana", 1, "0.57.0"), ("bia", 2, "0.57.0"), ("caio", 3, "0.58.0"),
                                    ("duda", 90, "0.40.0")]:
        store.record_activation(soon["chave"], name, f"pc-{name}", version, NOW - timedelta(days=days_ago))
    store.record_activation(later["chave"], "eva", "pc-eva", "0.58.0", NOW - timedelta(days=1))
    # vendas: duas neste mês, uma em março, uma pendente
    paid_order(store, "p1", 120000, NOW - timedelta(days=2), email="novo@cliente.com")
    paid_order(store, "p2", 30000, NOW - timedelta(days=1), tipo="renovacao", chave=later["chave"])
    paid_order(store, "p3", 50000, datetime(2026, 3, 15, 9, 0))
    store.create_order({"id": "p4", "tipo": "nova", "plano": "equipe", "vagas": 1, "periodo": "mensal",
                        "valor_centavos": 9900}, NOW)
    # testes: ana (pc-ana) virou cliente; "novo@cliente.com" comprou; zeca não
    store.create_trial("m1", "ana", "pc-ana", "", date(2026, 9, 1), date(2026, 9, 15))
    store.create_trial("m2", "x", "pc-x", "NOVO@cliente.com", date(2026, 9, 20), date(2026, 10, 4))
    store.create_trial("m3", "zeca", "pc-zeca", "", date(2026, 6, 1), date(2026, 6, 15))
    return soon, later, old


def test_summary_numbers(store):
    soon, later, old = build(store)
    data = dashboard.summary(store, NOW)
    lic_ = data["licencas"]
    # ativas: soon, later e a criada pelo pedido p1 (e p3); vencida e suspensa à parte
    assert lic_["vencidas"] == 1 and lic_["suspensas"] == 1 and lic_["ativas"] == 4
    assert lic_["vagas_em_uso"] == 4  # 3 na Padaria (duda está fora da janela) + 1 no Mercado
    assert [r["cliente"] for r in data["vencendo"]] == ["Padaria Sol"] and data["vencendo"][0]["dias"] == 10
    sales = data["vendas"]
    assert sales["pedidos_pagos"] == 3 and sales["total_centavos"] == 200000
    assert sales["ticket_medio_centavos"] == 66666
    months = {m["mes"]: m for m in sales["por_mes"]}
    assert len(months) == 12 and months["2026-10"]["centavos"] == 150000 and months["2026-03"]["pedidos"] == 1
    assert sales["por_mes"][-1]["mes"] == "2026-10" and sales["por_mes"][0]["mes"] == "2025-11"
    trials = data["testes"]
    assert trials["total"] == 3 and trials["convertidos"] == 2 and trials["taxa_conversao"] == 66.7
    assert trials["ultimos_30_dias"] == 1  # só o de 20/09
    assert data["versoes"][0] == {"versao": "0.57.0", "analistas": 2}
    assert {"versao": "0.40.0", "analistas": 1} not in data["versoes"]  # ativação antiga não conta


def test_empty_server(store):
    data = dashboard.summary(store, NOW)
    assert data["licencas"]["ativas"] == 0 and data["vendas"]["ticket_medio_centavos"] == 0
    assert data["testes"]["taxa_conversao"] == 0.0 and data["vencendo"] == [] and data["versoes"] == []


def test_endpoint_requires_admin_token(store):
    build(store)
    client = TestClient(create_app(store, KEYS[0], "tok", now=lambda: NOW))
    assert client.get("/admin/resumo").status_code == 401
    assert client.get("/admin/resumo", headers={"Authorization": "Bearer errado"}).status_code == 401
    ok = client.get("/admin/resumo", headers={"Authorization": "Bearer tok"})
    assert ok.status_code == 200 and ok.json()["licencas"]["ativas"] == 4
    closed = TestClient(create_app(store, KEYS[0], "", now=lambda: NOW))
    assert closed.get("/admin/resumo", headers={"Authorization": "Bearer "}).status_code == 503


def test_site_page_and_script():
    html = (ROOT / "site" / "admin" / "index.html").read_text(encoding="utf-8")
    assert 'data-page="admin"' in html and 'id="admin-login"' in html and 'type="password"' in html
    assert "/admin/" not in "".join(href for href, _ in __import__("scripts.gerar_site", fromlist=["NAV"]).NAV)
    js = (ROOT / "site" / "app.js").read_text(encoding="utf-8")
    admin_js = js[js.index("function adminPage"):js.index('var page = document.body')]
    assert "innerHTML" not in admin_js  # tudo do servidor entra como texto
    assert "sessionStorage" in admin_js and "localStorage" not in admin_js


def test_docs_mention_the_panel():
    for doc in ("servidor_licencas/README.md", "CHANGELOG.md", "docs/COLOCAR_A_VENDA.md"):
        text = (ROOT / doc).read_text(encoding="utf-8")
        assert "Painel do fornecedor" in text and "/admin/resumo" in text, doc
