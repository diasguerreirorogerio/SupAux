"""`/painel-equipe`: visão do gestor a partir da pasta da equipe.

Usa só o que já fica lá: a auditoria das consultas ao banco (`auditoria/`) e as notas
de clientes (`notas/`). Não lê conversas nem resultados de consultas.

    /painel-equipe            últimos 7 dias
    /painel-equipe hoje | semana | mes | <N dias>
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from core import notes as notes_mod
from core.query_log import QueryLog, _when
from tools.database_tools import QueryResult

PERIODS = {"hoje": 1, "semana": 7, "mes": 30, "mês": 30}
DEFAULT_DAYS = 7
MAX_DAYS = 366
TOP = 5


def parse_period(arg: str) -> tuple[int, str] | str:
    """(dias, rótulo) ou mensagem de uso."""
    arg = arg.strip().lower()
    if not arg:
        return DEFAULT_DAYS, "últimos 7 dias"
    if arg in PERIODS:
        days = PERIODS[arg]
        return days, "hoje" if days == 1 else f"últimos {days} dias"
    if arg.isdigit() and 1 <= int(arg) <= MAX_DAYS:
        return int(arg), f"últimos {int(arg)} dias"
    return "Uso: `/painel-equipe [hoje|semana|mes|<dias>]` — ex.: `/painel-equipe 30`."


def _since(days: int, now: datetime) -> datetime:
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start - timedelta(days=days - 1)


def collect_notes(team_dir: Path | None, since: datetime, db=None) -> list[tuple[str, str, datetime]]:
    """(cliente, analista, quando) das notas da equipe no período (do banco do SupAux ou da pasta)."""
    out = []
    if db is not None:
        try:
            return [(r["cliente"], r["analista"], r["quando"]) for r in db.query(
                "SELECT cliente, analista, quando FROM notas WHERE quando >= %s ORDER BY quando", (since,))]
        except Exception:  # noqa: BLE001 - banco fora do ar: o painel segue só com as consultas
            return out
    if team_dir is None:
        return out
    try:
        folders = [p for p in (Path(team_dir) / "notas").iterdir() if p.is_dir()]
    except OSError:
        return out
    for folder in folders:
        try:
            files = sorted(folder.glob("*.md"))
        except OSError:
            continue
        for path in files:
            title, entries = notes_mod._read_entries(path)
            for when, _ in entries:
                moment = notes_mod._when_key(when)
                if moment != datetime.max and moment >= since:
                    out.append((title or folder.name, path.stem, moment))
    return out


def build(qlog: QueryLog, team_dir: Path | None, days: int, label: str,
          now: datetime | None = None) -> tuple[str, QueryResult]:
    """Texto do painel e a tabela por analista (para `/exportar`)."""
    now = now or datetime.now()
    since = _since(days, now)
    queries = [e for e in qlog.team_entries() if _when(e.get("quando", "")) >= since]
    team_notes = collect_notes(team_dir, since, db=qlog.db)

    people: dict[str, dict] = defaultdict(lambda: {"consultas": 0, "ia": 0, "erros": 0,
                                                    "ms": 0, "notas": 0})
    for e in queries:
        p = people[e.get("usuario") or "?"]
        p["consultas"] += 1
        p["ia"] += e.get("origem") == "ia"
        p["erros"] += bool(e.get("erro"))
        p["ms"] += int(e.get("ms") or 0)
    for _, author, _ in team_notes:
        people[author]["notas"] += 1

    header = f"## 📊 Painel da equipe — {label} (desde {since:%d/%m/%Y})"
    if not queries and not team_notes:
        return (header + "\n\nNenhuma atividade registrada no período na pasta da equipe "
                "(consultas ao banco e notas de clientes).",
                QueryResult(["analista"], [], False))

    rows = []
    for name, p in sorted(people.items(), key=lambda kv: (-kv[1]["consultas"], kv[0])):
        avg = round(p["ms"] / p["consultas"]) if p["consultas"] else 0
        rows.append((name, p["consultas"], p["ia"], p["erros"], avg, p["notas"]))
    table = QueryResult(["analista", "consultas", "pela_ia", "com_erro", "tempo_medio_ms",
                         "notas"], rows, False)

    lines = [header, "", f"**{len(queries)}** consulta(s) ao banco, **{len(team_notes)}** "
             f"nota(s) de cliente, **{len(people)}** analista(s) ativo(s).", "",
             "| Analista | Consultas | Pela IA | Com erro | Tempo médio | Notas |",
             "|---|---|---|---|---|---|"]
    lines += [f"| {n} | {c} | {ia} | {er} | {ms} ms | {nt} |" for n, c, ia, er, ms, nt in rows]

    by_bank = Counter(e.get("banco") or "—" for e in queries)
    if by_bank:
        lines += ["", "**Consultas por banco:** "
                  + ", ".join(f"{b} ({n})" for b, n in by_bank.most_common())]
    slow = sorted((e for e in queries if not e.get("erro")), key=lambda e: -int(e.get("ms") or 0))
    slow = [e for e in slow if int(e.get("ms") or 0) >= 1000][:TOP]
    if slow:
        lines += ["", "**Consultas mais lentas:**", ""]
        lines += [f"- {int(e['ms']) / 1000:.1f} s — {e.get('usuario') or '?'} em {e['quando']}: "
                  f"`{_short(e['sql'])}`" for e in slow]
    errors = [e for e in queries if e.get("erro")][::-1][:TOP]
    if errors:
        lines += ["", "**Erros recentes:**", ""]
        lines += [f"- {e['quando']} — {e.get('usuario') or '?'}: {e['erro'][:100]} "
                  f"(`{_short(e['sql'], 50)}`)" for e in errors]
    clients = Counter(c for c, _, _ in team_notes)
    if clients:
        lines += ["", "**Clientes com mais notas:** "
                  + ", ".join(f"{c} ({n})" for c, n in clients.most_common(TOP))]
    where = "do banco do SupAux" if qlog.db is not None else "da pasta da equipe"
    lines += ["", f"*Dados {where}. Use `/exportar` para levar a tabela por "
              "analista ao Excel; detalhes em `/consultas-executadas equipe`.*"]
    return "\n".join(lines), table


def _short(sql: str, limit: int = 70) -> str:
    sql = " ".join(sql.split()).replace("|", "¦")
    return sql if len(sql) <= limit else sql[:limit].rstrip() + "…"
