"""`/saude-banco`: check-up rápido do PostgreSQL, só com leituras nas views de estatística.

Responde "o banco está com problema agora?": conexões perto do limite, consultas
rodando há muito tempo, sessões travadas esperando outra (bloqueio), transações
esquecidas abertas, cache e deadlocks. Cada verificação roda separada: se uma
falhar (ex.: falta de permissão), as outras continuam.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from tools import database_tools as db

LONG_MINUTES = 5
CONN_WARN = 0.8          # conexões em uso / máximo
CACHE_WARN = 95.0        # % de leituras atendidas pela memória
CACHE_MIN_READS = 10_000  # abaixo disso o cache ainda não diz nada

QUERIES = {
    "conexoes": (
        "SELECT SUM(CASE WHEN state = 'active' THEN 1 ELSE 0 END) AS ativas, "
        "COUNT(*) AS total, current_setting('max_connections')::int AS maximo "
        "FROM pg_stat_activity WHERE backend_type = 'client backend'"),
    "longas": (
        "SELECT pid, usename AS usuario, EXTRACT(EPOCH FROM now() - query_start)::int AS segundos, "
        "left(query, 80) AS consulta FROM pg_stat_activity "
        "WHERE state = 'active' AND backend_type = 'client backend' AND pid <> pg_backend_pid() "
        f"AND now() - query_start > interval '{LONG_MINUTES} minutes' "
        "ORDER BY segundos DESC LIMIT 5"),
    "bloqueios": (
        "SELECT pid, usename AS usuario, pg_blocking_pids(pid) AS bloqueado_por, "
        "EXTRACT(EPOCH FROM now() - query_start)::int AS segundos, left(query, 80) AS consulta "
        "FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid)) > 0 "
        "ORDER BY segundos DESC LIMIT 5"),
    "ociosas": (
        "SELECT pid, usename AS usuario, EXTRACT(EPOCH FROM now() - state_change)::int AS segundos, "
        "left(query, 80) AS ultima_consulta FROM pg_stat_activity "
        "WHERE state LIKE 'idle in transaction%' "
        f"AND now() - state_change > interval '{LONG_MINUTES} minutes' "
        "ORDER BY segundos DESC LIMIT 5"),
    "banco": (
        "SELECT pg_size_pretty(pg_database_size(current_database())) AS tamanho, "
        "round(100.0 * blks_hit / NULLIF(blks_hit + blks_read, 0), 1) AS cache, "
        "blks_hit + blks_read AS leituras, deadlocks "
        "FROM pg_stat_database WHERE datname = current_database()"),
}


@dataclass
class Check:
    icon: str
    name: str
    status: str
    details: list[str] = field(default_factory=list)


def _duration(seconds) -> str:
    seconds = int(seconds or 0)
    if seconds >= 3600:
        return f"{seconds // 3600}h{seconds % 3600 // 60:02d}"
    return f"{seconds // 60} min" if seconds >= 60 else f"{seconds} s"


def _session_lines(result: db.QueryResult, extra: str = "") -> list[str]:
    lines = []
    for row in result.rows:
        item = dict(zip(result.columns, row))
        text = " ".join(str(item.get("consulta") or item.get("ultima_consulta") or "").split())
        line = (f"pid {item['pid']} ({item.get('usuario') or '?'}), há "
                f"{_duration(item.get('segundos'))}")
        if extra and item.get(extra):
            line += f", esperando o pid {', '.join(str(p) for p in item[extra])}"
        lines.append(line + (f": `{text}`" if text else ""))
    return lines


def evaluate(results: dict[str, db.QueryResult | str]) -> list[Check]:
    """Transforma os resultados (ou a mensagem de erro de cada consulta) em verificações."""
    checks: list[Check] = []

    def failed(key: str, name: str) -> bool:
        value = results.get(key)
        if isinstance(value, str) or value is None:
            checks.append(Check("❔", name, f"não verificado: {value or 'sem resposta'}"))
            return True
        return False

    if not failed("conexoes", "Conexões"):
        ativas, total, maximo = results["conexoes"].rows[0]
        ratio = (total or 0) / maximo if maximo else 0
        icon = "⚠" if ratio >= CONN_WARN else "✅"
        checks.append(Check(icon, "Conexões", f"{total} de {maximo} ({ratio:.0%}), "
                                                f"{ativas or 0} executando agora"))
    if not failed("bloqueios", "Bloqueios"):
        rows = results["bloqueios"]
        checks.append(Check("🔴", "Bloqueios", f"{len(rows.rows)} sessão(ões) travada(s) "
                                               "esperando outra", _session_lines(rows, "bloqueado_por"))
                      if rows.rows else Check("✅", "Bloqueios", "nenhuma sessão esperando outra"))
    if not failed("longas", "Consultas longas"):
        rows = results["longas"]
        checks.append(Check("⚠", "Consultas longas", f"{len(rows.rows)} rodando há mais de "
                                                     f"{LONG_MINUTES} min", _session_lines(rows))
                      if rows.rows else Check("✅", "Consultas longas",
                                              f"nenhuma acima de {LONG_MINUTES} min"))
    if not failed("ociosas", "Transações esquecidas"):
        rows = results["ociosas"]
        checks.append(Check("⚠", "Transações esquecidas",
                            f"{len(rows.rows)} aberta(s) e parada(s) há mais de {LONG_MINUTES} "
                            "min (seguram bloqueios e atrapalham a limpeza)", _session_lines(rows))
                      if rows.rows else Check("✅", "Transações esquecidas", "nenhuma"))
    if not failed("banco", "Banco"):
        tamanho, cache, leituras, deadlocks = results["banco"].rows[0]
        if cache is None or (leituras or 0) < CACHE_MIN_READS:
            checks.append(Check("ℹ", "Cache", "pouco uso desde a última reinicialização"))
        else:
            icon = "⚠" if float(cache) < CACHE_WARN else "✅"
            checks.append(Check(icon, "Cache", f"{float(cache):.1f}% das leituras vêm da memória"))
        checks.append(Check("⚠" if deadlocks else "✅", "Deadlocks",
                            f"{deadlocks} desde a última reinicialização das estatísticas"))
        checks.append(Check("ℹ", "Tamanho", str(tamanho)))
    return checks


def run(cfg: db.DbConfig, runner: Callable = db.run_readonly_query) -> dict:
    results: dict[str, db.QueryResult | str] = {}
    for key, sql in QUERIES.items():
        try:
            results[key] = runner(sql, cfg)
        except db.DatabaseUnavailable:
            raise  # sem conexão nenhuma verificação faz sentido
        except Exception as exc:  # noqa: BLE001 - ex.: sem permissão numa view
            results[key] = str(exc).strip().splitlines()[0] if str(exc).strip() else "erro"
    return results


def report(checks: list[Check], label: str) -> str:
    worst = ("🔴" if any(c.icon == "🔴" for c in checks)
             else "⚠" if any(c.icon == "⚠" for c in checks) else "✅")
    verdict = {"🔴": "há sessões travadas agora", "⚠": "pontos de atenção",
               "✅": "nada preocupante agora"}[worst]
    lines = [f"## Saúde do banco {label} — {worst} {verdict}", "",
             "| | Verificação | Situação |", "|---|---|---|"]
    lines += [f"| {c.icon} | {c.name} | {c.status} |" for c in checks]
    for c in checks:
        if c.details:
            lines += ["", f"**{c.name}:**"] + [f"- {d}" for d in c.details]
    if worst == "🔴":
        lines += ["", "*Quem está travando é o pid em \"esperando o pid\". Encerrar sessões é "
                      "com o DBA: o SupAux só lê.*"]
    return "\n".join(lines)
