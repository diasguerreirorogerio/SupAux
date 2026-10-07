"""Painel do fornecedor (`GET /admin/resumo` e a página /admin/ do site).

Tudo sai do banco que o servidor já mantém: licenças, pedidos pagos, testes e ativações.
Um teste conta como **convertido** quando aquele computador (ou o e-mail informado) passou
a usar uma licença paga depois.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta

from servidor_licencas.store import SEAT_WINDOW_DAYS, Store

EXPIRING_DAYS = 30
MONTHS = 12


def _months_back(today: date, count: int) -> list[str]:
    year, month, out = today.year, today.month, []
    for _ in range(count):
        out.append(f"{year:04d}-{month:02d}")
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    return list(reversed(out))


def summary(store: Store, now: datetime) -> dict:
    today = now.date()
    licenses = store.list()
    activations = store.all_activations()
    recent_cut = now - timedelta(days=SEAT_WINDOW_DAYS)
    recent = [a for a in activations if datetime.fromisoformat(a["ultima"]) >= recent_cut]

    active, expiring = [], []
    counts = Counter()
    for row in licenses:
        expires = date.fromisoformat(row["validade"])
        if row["situacao"] != "ativa":
            counts["suspensas"] += 1
        elif expires < today:
            counts["vencidas"] += 1
        else:
            counts["ativas"] += 1
            active.append(row)
            days = (expires - today).days
            if days <= EXPIRING_DAYS:
                expiring.append({"chave": row["chave"], "cliente": row["cliente"], "email": row["email"],
                                 "plano": row["plano"], "vagas": row["vagas"], "validade": row["validade"],
                                 "dias": days})
    in_use = {}
    for a in recent:
        in_use.setdefault(a["chave"], set()).add(a["analista"])
    active_keys = {row["chave"]: row["vagas"] for row in active}
    seats_used = sum(min(len(in_use.get(k, ())), seats) for k, seats in active_keys.items())

    paid = [o for o in store.list_orders() if o["status"] == "pago"]
    months = {m: {"mes": m, "pedidos": 0, "centavos": 0} for m in _months_back(today, MONTHS)}
    for order in paid:
        month = (order["pago_em"] or order["criado"])[:7]
        if month in months:
            months[month]["pedidos"] += 1
            months[month]["centavos"] += order["valor_centavos"]
    total = sum(o["valor_centavos"] for o in paid)

    paid_machines = {(a["analista"], a["computador"]) for a in activations}
    paid_emails = {r["email"].strip().lower() for r in licenses if r["email"].strip()}
    trials = store.list_trials()
    converted = [t for t in trials if (t["analista"], t["computador"]) in paid_machines
                 or (t["email"].strip() and t["email"].strip().lower() in paid_emails)]
    trial_cut = now - timedelta(days=30)
    versions = Counter(a["versao"] or "?" for a in recent)
    return {
        "gerado": now.isoformat(timespec="seconds"),
        "licencas": {"ativas": counts["ativas"], "vencidas": counts["vencidas"],
                     "suspensas": counts["suspensas"], "vagas_contratadas": sum(active_keys.values()),
                     "vagas_em_uso": seats_used},
        "vencendo": sorted(expiring, key=lambda r: (r["dias"], r["cliente"])),
        "vendas": {"total_centavos": total, "pedidos_pagos": len(paid),
                   "ticket_medio_centavos": total // len(paid) if paid else 0,
                   "por_mes": list(months.values())},
        "testes": {"total": len(trials), "convertidos": len(converted),
                   "taxa_conversao": round(100 * len(converted) / len(trials), 1) if trials else 0.0,
                   "ultimos_30_dias": sum(1 for t in trials if datetime.fromisoformat(t["inicio"]) >= trial_cut)},
        "versoes": [{"versao": v, "analistas": n} for v, n in versions.most_common()],
    }
