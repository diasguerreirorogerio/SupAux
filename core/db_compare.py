"""`/comparar`: a mesma consulta em dois bancos (ex.: Produção × Homologação).

Mostra só o que muda: linhas que existem só de um lado e, quando a 1ª coluna
identifica a linha (valores únicos dos dois lados), quais colunas mudaram.
Útil para "em homologação funciona e em produção não": parâmetros, cadastros,
permissões e versões diferentes entre ambientes.
"""
from __future__ import annotations

import re
from collections import Counter

from tools.database_tools import QueryResult, _cell

MAX_LINES = 20
_PROFILE_TOKEN = re.compile(r'\s*("([^"]+)"|\S+)')


def split_profiles(arg: str, is_profile) -> tuple[list[str], str]:
    """'Produção Homologação SELECT …' -> (['Produção', 'Homologação'], 'SELECT …').

    Aceita nomes entre aspas ("Banco Novo"); com um só perfil, o outro é o ativo."""
    names: list[str] = []
    rest = arg
    for _ in range(2):
        m = _PROFILE_TOKEN.match(rest)
        if not m:
            break
        name = m.group(2) or m.group(1)
        if not is_profile(name):
            break
        names.append(name)
        rest = rest[m.end():]
    return names, rest.strip()


def _key_mode(a: QueryResult, b: QueryResult) -> bool:
    if len(a.columns) < 2:
        return False
    keys_a = [_cell(r[0]) for r in a.rows]
    keys_b = [_cell(r[0]) for r in b.rows]
    return len(set(keys_a)) == len(keys_a) and len(set(keys_b)) == len(keys_b)


def _row_text(columns: list[str], row: tuple) -> str:
    return ", ".join(f"{c}={_cell(v)}" for c, v in zip(columns, row))


def _section(title: str, items: list[str]) -> list[str]:
    if not items:
        return []
    lines = ["", f"**{title}** ({len(items)})", ""]
    lines += [f"- {item}" for item in items[:MAX_LINES]]
    if len(items) > MAX_LINES:
        lines.append(f"- … e mais {len(items) - MAX_LINES}")
    return lines


def compare(a: QueryResult, b: QueryResult, name_a: str, name_b: str) -> str:
    header = f"## {name_a} × {name_b}"
    if [c.lower() for c in a.columns] != [c.lower() for c in b.columns]:
        return "\n".join([
            header, "", "⚠ As colunas são diferentes (estrutura das tabelas diverge):", "",
            f"- **{name_a}:** " + (", ".join(f"`{c}`" for c in a.columns) or "nenhuma"),
            f"- **{name_b}:** " + (", ".join(f"`{c}`" for c in b.columns) or "nenhuma"),
        ])
    lines = [header, "", f"{len(a.rows)} linha(s) em **{name_a}**, "
                         f"{len(b.rows)} em **{name_b}**."]
    if a.truncated or b.truncated:
        lines.append("*⚠ Resultado truncado pelo limite de linhas: use filtros para comparar "
                     "tudo.*")
    columns = a.columns
    if _key_mode(a, b):
        rows_a = {_cell(r[0]): r for r in a.rows}
        rows_b = {_cell(r[0]): r for r in b.rows}
        key = columns[0]
        only_a = [_row_text(columns, rows_a[k]) for k in rows_a if k not in rows_b]
        only_b = [_row_text(columns, rows_b[k]) for k in rows_b if k not in rows_a]
        changed = []
        for k in rows_a:
            if k not in rows_b:
                continue
            diffs = [f"`{c}`: {_cell(va)} → {_cell(vb)}"
                     for c, va, vb in zip(columns[1:], rows_a[k][1:], rows_b[k][1:])
                     if _cell(va) != _cell(vb)]
            if diffs:
                changed.append(f"{key}={k}: " + "; ".join(diffs))
        same = len(rows_a) - len(only_a) - len(changed)
        lines += _section(f"Só em {name_a}", only_a)
        lines += _section(f"Só em {name_b}", only_b)
        lines += _section(f"Diferentes ({name_a} → {name_b})", changed)
    else:  # sem chave confiável: compara linhas inteiras (com repetições)
        count_a = Counter(tuple(_cell(v) for v in r) for r in a.rows)
        count_b = Counter(tuple(_cell(v) for v in r) for r in b.rows)
        fmt = lambda row: ", ".join(f"{c}={v}" for c, v in zip(columns, row))  # noqa: E731
        only_a = [fmt(r) for r in (count_a - count_b).elements()]
        only_b = [fmt(r) for r in (count_b - count_a).elements()]
        changed = []
        same = sum((count_a & count_b).values())
        lines += _section(f"Só em {name_a}", only_a)
        lines += _section(f"Só em {name_b}", only_b)
    if not (only_a or only_b or changed):
        lines += ["", f"✅ Resultados iguais nos dois bancos ({same} linha(s))."]
    else:
        lines += ["", f"*{same} linha(s) iguais nos dois bancos.*"]
    return "\n".join(lines)
