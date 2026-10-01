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


# --------------------------- sugestão de índice ---------------------------- #
_EQUALITY = (exp.EQ, exp.In, exp.Is)
_RANGE = (exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Between, exp.Like)
MAX_INDEX_COLUMNS = 3


def _comparison_of(node: exp.Expression) -> exp.Expression | None:
    """Sobe por parênteses/casts até a comparação que usa a coluna (ou a função dela)."""
    parent = node.parent
    while isinstance(parent, (exp.Paren, exp.Cast)):
        node, parent = parent, parent.parent
    return parent if isinstance(parent, _EQUALITY + _RANGE) else None


def index_suggestion(relation: str, filter_text: str) -> str:
    """`CREATE INDEX` sugerido a partir do filtro de um Seq Scan ('' se não der para sugerir).

    Só texto para o DBA avaliar: o SupAux nunca executa nada além de SELECT/EXPLAIN.
    Colunas de igualdade vêm antes das de intervalo; LIKE começando com % fica de fora
    (índice comum não ajuda nesse caso)."""
    try:
        tree = sqlglot.parse_one(filter_text, read="postgres")
    except Exception:  # noqa: BLE001 - filtro em formato inesperado: sem sugestão
        return ""
    equality: list[str] = []
    ranges: list[str] = []
    for column in tree.find_all(exp.Column, bfs=False):  # na ordem do texto
        target: exp.Expression = column
        if isinstance(column.parent, exp.Func) and not isinstance(column.parent, exp.Cast):
            target = column.parent  # ex.: lower(email) -> índice de expressão
        comparison = _comparison_of(target)
        if comparison is None:
            continue
        if isinstance(comparison, exp.Like):
            pattern = comparison.expression
            literal = pattern.this if isinstance(pattern, exp.Cast) else pattern
            if isinstance(literal, exp.Literal) and str(literal.this).startswith("%"):
                continue
        text = column.name if target is column else f"({target.sql(dialect='postgres')})"
        bucket = equality if isinstance(comparison, _EQUALITY) else ranges
        if text not in equality + ranges:
            bucket.append(text)
    columns = (equality + ranges)[:MAX_INDEX_COLUMNS]
    if not columns or not relation:
        return ""
    plain = [re.sub(r"\W+", "_", c).strip("_") for c in columns]
    name = f"idx_{relation}_{'_'.join(plain)}".lower()[:63]
    return f"CREATE INDEX CONCURRENTLY {name} ON {relation} ({', '.join(columns)});"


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
            suggestion = index_suggestion(relation, node.get("Filter", ""))
            if suggestion:
                hint += (f" Sugestão para o DBA avaliar (o SupAux não executa): "
                         f"`{suggestion}`")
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
