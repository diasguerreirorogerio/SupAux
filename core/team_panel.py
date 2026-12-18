"""`/painel-equipe`: visão do gestor a partir da pasta da equipe ou do banco do SupAux.

Usa a auditoria das consultas ao banco e as notas de clientes. Com o banco do SupAux, mostra também,
por analista, quantos atendimentos houve, o tempo de atendimento, as avaliações 👍/👎 e a nota média
dos clientes (`/satisfacao`): só os números, nunca o conteúdo das conversas nem os comentários. Não mostra resultados de consultas.

    /painel-equipe            últimos 7 dias
    /painel-equipe hoje | semana | mes | <N dias>
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from core import notes as notes_mod
from core import satisfaction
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


def collect_attendance(db, since: datetime, clients: list[str] | None = None,
                       mentions: Counter | None = None) -> dict[str, dict]:
    """Por analista, do banco do SupAux: atendimentos, segundos de atendimento, 👍 e 👎 no período.

    Lê o texto das conversas só para medir o tempo (pausas longas não contam) e, com `clients` e
    `mentions`, contar em quantos atendimentos cada cliente das notas aparece; nada do texto sai daqui."""
    from core import appdb
    from core.report import active_seconds

    out: dict[str, dict] = defaultdict(lambda: {"atendimentos": 0, "segundos": 0, "positivas": 0, "negativas": 0})
    if db is None:
        return {}
    try:
        for r in db.query("SELECT analista, texto FROM conversas WHERE iniciada >= %s", (since,)):
            out[r["analista"]]["atendimentos"] += 1
            out[r["analista"]]["segundos"] += active_seconds(r["texto"])
            if clients and mentions is not None:
                mentions.update(notes_mod.find_clients(r["texto"], clients, limit=3))
        for r in db.query("SELECT analista, avaliacao, count(*) AS n FROM avaliacoes WHERE quando >= %s "
                          "GROUP BY analista, avaliacao", (since,)):
            out[r["analista"]]["positivas" if r["avaliacao"] == "positiva" else "negativas"] += int(r["n"])
    except appdb.AppDbError:
        return {}  # banco fora do ar: o painel segue com o resto
    return dict(out)


def _client_names(db) -> list[str]:
    """Clientes das notas (o nome como foi cadastrado), do banco do SupAux."""
    if db is None:
        return []
    from core import appdb

    try:
        return [r["cliente"] for r in db.query(
            "SELECT DISTINCT ON (chave) cliente FROM notas ORDER BY chave, quando, id")]
    except appdb.AppDbError:
        return []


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
    clients = _client_names(qlog.db)
    mentions: Counter = Counter()
    attendance = collect_attendance(qlog.db, since, clients, mentions)
    for name in attendance:
        people[name]  # analista que só atendeu (sem consultas nem notas) também aparece
    scores = satisfaction.team_averages(qlog.db, since)  # LGPD: só média e quantidade
    for name in scores:
        people[name]

    header = f"## 📊 Painel da equipe — {label} (desde {since:%d/%m/%Y})"
    if not queries and not team_notes and not attendance and not scores:
        return (header + "\n\nNenhuma atividade registrada no período "
                "(consultas ao banco, notas de clientes e atendimentos).",
                QueryResult(["analista"], [], False))

    rows = []
    for name, p in sorted(people.items(), key=lambda kv: (-kv[1]["consultas"], kv[0])):
        avg = round(p["ms"] / p["consultas"]) if p["consultas"] else 0
        rows.append((name, p["consultas"], p["ia"], p["erros"], avg, p["notas"]))
    columns = ["analista", "consultas", "pela_ia", "com_erro", "tempo_medio_ms", "notas"]

    summary = (f"**{len(queries)}** consulta(s) ao banco, **{len(team_notes)}** nota(s) de cliente, "
               f"**{len(people)}** analista(s) ativo(s).")
    if qlog.db is not None:  # banco do SupAux: atendimentos e avaliações de cada um
        from core.report import describe_time

        blank = {"atendimentos": 0, "segundos": 0, "positivas": 0, "negativas": 0}
        stats = [attendance.get(r[0], blank) for r in rows]
        rows = [r + (a["atendimentos"], round(a["segundos"] / 60), a["positivas"], a["negativas"],
                     round(scores[r[0]][0], 1) if r[0] in scores else None, scores.get(r[0], (0, 0))[1])
                for r, a in zip(rows, stats)]
        columns += ["atendimentos", "minutos_atendimento", "positivas", "negativas",
                    "satisfacao_media", "satisfacao_respostas"]
        total = sum(a["atendimentos"] for a in attendance.values())
        summary += (f" **{total}** atendimento(s) em "
                    f"{describe_time(sum(a['segundos'] for a in attendance.values()))}.")
        lines = [header, "", summary, "",
                 "| Analista | Atendimentos | Tempo | 👍 | 👎 | Satisfação | Consultas | Pela IA | Com erro "
                 "| Tempo médio | Notas |",
                 "|---|---|---|---|---|---|---|---|---|---|---|"]
        lines += [f"| {n} | {at} | {describe_time(mins * 60) if at else '—'} | {pos} | {neg} "
                  f"| {_score(avg, k)} | {c} | {ia} | {er} | {ms} ms | {nt} |"
                  for n, c, ia, er, ms, nt, at, mins, pos, neg, avg, k in rows]
        if scores:
            everyone = sum(k for _, k in scores.values())
            mean = sum(a * k for a, k in scores.values()) / everyone
            lines += ["", f"**Satisfação dos clientes:** {satisfaction.fmt_average(mean)} de 5 em "
                      f"{everyone} resposta(s) (só a média de cada analista; os comentários ficam com ele)."]
    else:
        lines = [header, "", summary, "",
                 "| Analista | Consultas | Pela IA | Com erro | Tempo médio | Notas |",
                 "|---|---|---|---|---|---|"]
        lines += [f"| {n} | {c} | {ia} | {er} | {ms} ms | {nt} |" for n, c, ia, er, ms, nt in rows]
    table = QueryResult(columns, rows, False)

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
    noted = Counter(c for c, _, _ in team_notes)
    if noted:
        lines += ["", "**Clientes com mais notas:** "
                  + ", ".join(f"{c} ({n})" for c, n in noted.most_common(TOP))]
    returning = [(c, n) for c, n in mentions.most_common(TOP) if n >= 2]
    if returning:
        lines += ["", "**Clientes que mais voltaram** (atendimentos que citam o cliente): "
                  + ", ".join(f"{c} ({n})" for c, n in returning)
                  + ". Vale olhar se é o mesmo problema voltando."]
    where = "do banco do SupAux" if qlog.db is not None else "da pasta da equipe"
    lines += ["", f"*Dados {where}. Use `/exportar` para levar a tabela por "
              "analista ao Excel; detalhes em `/consultas-executadas equipe`.*"]
    return "\n".join(lines), table


def _score(avg: float | None, count: int) -> str:
    return f"{satisfaction.fmt_average(avg)} ({count})" if avg is not None else "—"


def _short(sql: str, limit: int = 70) -> str:
    sql = " ".join(sql.split()).replace("|", "¦")
    return sql if len(sql) <= limit else sql[:limit].rstrip() + "…"
