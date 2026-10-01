"""`/explicar-sql`: o que uma consulta faz e por que pode estar lenta.

- Estrutura (sempre, sem banco nem IA): tabelas, junções, filtros, agrupamento,
  ordenação e limite, lidos pelo parser SQL (sqlglot).
- Plano (com banco): `EXPLAIN` sem `ANALYZE` (o banco só planeja, não executa),
  resumido em árvore e com alertas: leitura completa de tabela grande, ordenação
  ou junção pesada, consulta muito cara.
"""
from __future__ import annotations

import re

import sqlglot
from sqlglot import exp

BIG_TABLE_ROWS = 10_000     # Seq Scan acima disso merece um índice
HEAVY_ROWS = 100_000        # Sort / junção acima disso pesa
HEAVY_COST = 100_000        # custo total estimado que já é "consulta pesada"
MAX_PLAN_LINES = 25
_JOIN_NAMES = {"": "junção", "inner": "junção", "left": "junção LEFT (mantém linhas sem par)",
               "right": "junção RIGHT", "full": "junção FULL", "cross": "produto cartesiano (CROSS)"}


def _short(node: exp.Expression | None, limit: int = 160) -> str:
    text = node.sql(dialect="postgres") if node is not None else ""
    text = re.sub(r"%\((\w+)\)s", r":\1", text)  # parâmetros como o analista escreveu
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def structure(sql: str) -> list[str]:
    """Descrição da consulta em tópicos (a consulta já deve ter sido validada)."""
    tree = sqlglot.parse_one(sql, read="postgres")
    lines: list[str] = []
    ctes = [c.alias for c in tree.find_all(exp.CTE)]
    if ctes:
        lines.append("**Etapas nomeadas (WITH):** " + ", ".join(f"`{c}`" for c in ctes))
    select = tree if isinstance(tree, exp.Select) else tree.find(exp.Select)
    if isinstance(tree, exp.Union):
        lines.append("**Combina resultados** de mais de uma consulta (UNION).")
    if select is None:
        return lines or ["Consulta sem SELECT reconhecível."]

    tables = []
    source = select.args.get("from_") or select.args.get("from")  # nome muda entre versões
    if source is not None:
        tables += [t for t in source.find_all(exp.Table)]
    joins = select.args.get("joins") or []
    names = []
    for t in tables:
        names.append(f"`{t.name}`" + (f" ({t.alias})" if t.alias else ""))
    if names:
        lines.append("**Lê de:** " + ", ".join(names))
    for j in joins:
        table = j.find(exp.Table)
        kind = _JOIN_NAMES.get((j.side or j.kind or "").lower(), "junção")
        on = j.args.get("on")
        target = f"`{table.name}`" if table is not None else "subconsulta"
        lines.append(f"- {kind} com {target}" + (f" quando `{_short(on)}`" if on is not None else ""))
        if on is None and not j.args.get("using") and (j.kind or "").lower() != "cross":
            lines.append("  - ⚠ junção sem condição (ON): pode multiplicar as linhas.")

    columns = select.expressions
    if any(isinstance(c, exp.Star) or c.find(exp.Star) and not c.find(exp.Count) for c in columns):
        lines.append("**Retorna:** todas as colunas (`*`) — liste só as necessárias se ficar lento.")
    elif columns:
        shown = ", ".join(f"`{_short(c, 40)}`" for c in columns[:8])
        more = f" e mais {len(columns) - 8}" if len(columns) > 8 else ""
        lines.append(f"**Retorna:** {shown}{more}")
    if select.args.get("distinct"):
        lines.append("**Sem repetições** (DISTINCT).")
    where = select.args.get("where")
    if where is not None:
        lines.append(f"**Filtra:** `{_short(where.this)}`")
    elif tables:
        lines.append("**Filtra:** nada — traz todas as linhas das tabelas.")
    group = select.args.get("group")
    if group is not None:
        lines.append("**Agrupa por:** " + ", ".join(f"`{_short(g, 40)}`" for g in group.expressions))
    having = select.args.get("having")
    if having is not None:
        lines.append(f"**Só grupos onde:** `{_short(having.this)}`")
    order = tree.args.get("order") or select.args.get("order")
    if order is not None:
        lines.append("**Ordena por:** " + ", ".join(f"`{_short(o, 40)}`" for o in order.expressions))
    limit = tree.args.get("limit") or select.args.get("limit")
    if limit is not None:
        lines.append(f"**Limite:** {_short(limit.expression)} linha(s)")
    subqueries = [s for s in select.find_all(exp.Subquery)]
    if subqueries:
        lines.append(f"**Subconsultas:** {len(subqueries)}")
    params = list(dict.fromkeys(p.name for p in tree.find_all(exp.Placeholder) if p.name))
    if params:
        lines.append("**Parâmetros:** " + ", ".join(f"`:{p}`" for p in params))
    return lines


# --------------------------------- plano ---------------------------------- #
def _describe_node(node: dict) -> str:
    kind = node.get("Node Type", "?")
    relation = node.get("Relation Name")
    index = node.get("Index Name")
    text = kind
    if relation:
        text += f" em {relation}"  # dentro de bloco de código: sem crases
    if index:
        text += f" (índice {index})"
    text += f" — ~{int(node.get('Plan Rows', 0)):,} linha(s)".replace(",", ".")
    for key, label in (("Index Cond", "condição"), ("Filter", "filtro"),
                       ("Hash Cond", "junção"), ("Sort Key", "ordem")):
        value = node.get(key)
        if value:
            value = ", ".join(value) if isinstance(value, list) else value
            text += f"; {label}: {value}"
    return text


def _walk(node: dict, depth: int = 0):
    yield depth, node
    for child in node.get("Plans", []) or []:
        yield from _walk(child, depth + 1)


def plan_alerts(plan: dict) -> list[str]:
    alerts: list[str] = []
    for _, node in _walk(plan):
        kind = node.get("Node Type", "")
        rows = float(node.get("Plan Rows", 0))
        relation = node.get("Relation Name", "")
        if kind == "Seq Scan" and rows >= BIG_TABLE_ROWS:
            hint = (f" Um índice nas colunas de `{node['Filter']}` pode ajudar."
                    if node.get("Filter") else " Sem filtro, a tabela inteira é lida.")
            alerts.append(f"⚠ Leitura completa da tabela `{relation}` (~{int(rows):,} linhas)."
                          .replace(",", ".") + hint)
        elif kind == "Sort" and rows >= HEAVY_ROWS:
            alerts.append(f"⚠ Ordenação de ~{int(rows):,} linhas: um `LIMIT` ou um índice na "
                          "ordem pedida reduz o trabalho.".replace(",", "."))
        elif kind == "Nested Loop" and rows >= HEAVY_ROWS:
            alerts.append(f"⚠ Junção em laço gerando ~{int(rows):,} linhas: confira as "
                          "condições de junção (ON).".replace(",", "."))
    cost = float(plan.get("Total Cost", 0))
    if cost >= HEAVY_COST:
        alerts.append(f"⚠ Custo estimado alto ({cost:,.0f}): a consulta pode demorar ou "
                      "pesar no banco em horário de pico.".replace(",", "."))
    return alerts


def plan_report(plan: dict) -> str:
    lines = []
    for depth, node in _walk(plan):
        if len(lines) == MAX_PLAN_LINES:
            lines.append("  …")
            break
        lines.append("  " * depth + "→ " + _describe_node(node))
    alerts = plan_alerts(plan)
    parts = ["**Plano do banco** (estimado com EXPLAIN, a consulta não foi executada):",
             "", "```", *lines, "```", ""]
    parts += alerts or ["✅ Nada preocupante no plano: usa índices ou lê poucas linhas."]
    return "\n".join(parts)
