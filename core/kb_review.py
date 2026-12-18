"""`/revisar-base`: documentos da base que merecem uma revisão, com a sugestão do que fazer.

Cruza o uso da base (`core/kb_usage.py`: em quais respostas cada documento entrou), as avaliações
👍/👎 dessas respostas e a data em que cada arquivo foi alterado pela última vez. Aponta:

- documentos com mais 👎 que 👍 (o conteúdo provavelmente está errado ou desatualizado);
- documentos muito usados e antigos (vale conferir primeiro: muita resposta depende deles);
- documentos sem uso há meses (ou nunca usados desde que o SupAux registra o uso);
- documentos antigos que quase não são usados.

Só lê: não altera nem move nenhum documento.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from rag.retrieval import display_source
from tools.database_tools import QueryResult

DEFAULT_MONTHS = 6     # sem uso há mais que isso: candidato a revisar
OLD_MONTHS = 12        # arquivo sem alteração há mais que isso: antigo
BUSY_USES = 5          # usos nos últimos meses para contar como "muito usado"
SHOW = 20
MAX_MONTHS = 60


@dataclass
class Item:
    source: str
    reason: str          # "avaliacao", "usado_antigo", "sem_uso", "antigo"
    suggestion: str
    last_use: datetime | None
    modified: datetime | None
    uses: int            # usos no período olhado
    good: int
    bad: int


PRIORITY = {"avaliacao": 0, "usado_antigo": 1, "sem_uso": 2, "antigo": 3}


def _date(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text)[:19])
    except ValueError:
        return None


def _norm(text) -> str:
    return " ".join(str(text or "").lower().split())[:300]


def _mtime(path: Path) -> datetime | None:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime)
    except OSError:
        return None


def parse_args(arg: str) -> tuple[int, str] | str:
    """'[meses] [xlsx|csv]' -> (meses, formato). Texto de erro se não entender."""
    months, fmt = DEFAULT_MONTHS, ""
    for word in arg.lower().split():
        if word in ("xlsx", "csv"):
            fmt = word
        elif word.rstrip("m").isdigit() and 1 <= int(word.rstrip("m")) <= MAX_MONTHS:
            months = int(word.rstrip("m"))
        else:
            return ("Uso: `/revisar-base` (sem uso há 6 meses), `/revisar-base 3` (3 meses) ou "
                    "`/revisar-base xlsx` para a planilha.")
    return months, fmt


def review(indexed: list[str], usage: list[dict], feedback: list[dict], locate: Callable[[str], Path],
           months: int = DEFAULT_MONTHS, now: datetime | None = None) -> list[Item]:
    """Documentos a revisar, os mais urgentes primeiro."""
    now = now or datetime.now()
    since = now - timedelta(days=30 * months)
    old = now - timedelta(days=30 * OLD_MONTHS)
    votes: dict[tuple[str, str], list[str]] = {}
    for f in feedback:
        when = str(f.get("quando", ""))
        votes.setdefault((when[:10], _norm(f.get("pergunta"))), []).append(f.get("avaliacao", ""))
    last: dict[str, datetime] = {}
    recent: dict[str, int] = {}
    good: dict[str, int] = {}
    bad: dict[str, int] = {}
    for entry in usage:
        when = _date(entry.get("quando", ""))
        if when is None:
            continue
        rated = votes.get((when.date().isoformat(), _norm(entry.get("pergunta"))), [])
        for source in entry.get("fontes") or []:
            if when > last.get(source, datetime.min):
                last[source] = when
            if when >= since:
                recent[source] = recent.get(source, 0) + 1
            good[source] = good.get(source, 0) + rated.count("positiva")
            bad[source] = bad.get(source, 0) + rated.count("negativa")

    items = []
    for source in sorted(set(indexed)):
        modified = _mtime(locate(source))
        used, plus, minus = recent.get(source, 0), good.get(source, 0), bad.get(source, 0)
        seen = last.get(source)
        is_old = modified is not None and modified < old
        if minus > plus and minus >= 2:
            reason = "avaliacao"
            suggestion = (f"{minus} 👎 contra {plus} 👍 nas respostas com ele: corrija ou atualize o conteúdo "
                          "(veja as perguntas em `/feedback`).")
        elif is_old and used >= BUSY_USES:
            reason = "usado_antigo"
            suggestion = (f"muito usado ({used}×) e sem alteração há mais de {OLD_MONTHS} meses: confira se "
                          "telas, versões e valores ainda batem.")
        elif seen is None or seen < since:
            reason = "sem_uso"
            suggestion = ("nunca entrou numa resposta: melhore o título e as palavras que o cliente usa, ou "
                          "arquive se não serve mais." if seen is None else
                          f"sem uso há mais de {months} meses: confira se ainda vale ou se pode ser arquivado.")
        elif is_old and used <= 1:
            reason = "antigo"
            suggestion = f"pouco usado e sem alteração há mais de {OLD_MONTHS} meses: confira se ainda vale."
        else:
            continue
        items.append(Item(source, reason, suggestion, seen, modified, used, plus, minus))
    items.sort(key=lambda i: (PRIORITY[i.reason], -i.bad, -i.uses, i.last_use or datetime.min, i.source))
    return items


def _when(value: datetime | None) -> str:
    return f"{value:%d/%m/%Y}" if value else "—"


def tracking_since(usage: list[dict]) -> datetime | None:
    dates = [d for d in (_date(e.get("quando", "")) for e in usage) if d]
    return min(dates) if dates else None


def report(items: list[Item], total: int, usage: list[dict], months: int = DEFAULT_MONTHS,
           exported: Path | None = None, now: datetime | None = None) -> str:
    now = now or datetime.now()
    if not total:
        return "A base de conhecimento está vazia: não há o que revisar."
    if not items:
        return (f"✅ Nenhum documento da base precisa de revisão agora ({total} documento(s) olhados: todos "
                f"usados nos últimos {months} meses, sem 👎 demais e sem arquivo antigo esquecido).")
    counts = {r: sum(i.reason == r for i in items) for r in PRIORITY}
    lines = [f"## 🧹 Revisar a base — {len(items)} de {total} documento(s)", ""]
    parts = []
    if counts["avaliacao"]:
        parts.append(f"{counts['avaliacao']} com mais 👎 que 👍")
    if counts["usado_antigo"]:
        parts.append(f"{counts['usado_antigo']} muito usado(s) e antigo(s)")
    if counts["sem_uso"]:
        parts.append(f"{counts['sem_uso']} sem uso há mais de {months} meses")
    if counts["antigo"]:
        parts.append(f"{counts['antigo']} antigo(s) e pouco usado(s)")
    lines.append("**Encontrei:** " + "; ".join(parts) + ". Os mais urgentes vêm primeiro.")
    started = tracking_since(usage)
    if started is None:
        lines.append("*O SupAux ainda não registrou nenhum uso da base: \"sem uso\" aqui quer dizer só que "
                     "nenhuma resposta usou o documento até agora.*")
    elif started > now - timedelta(days=30 * months):
        lines.append(f"*O uso da base é registrado desde {started:%d/%m/%Y}: \"sem uso\" conta só a partir daí.*")
    lines += ["", "| Documento | Último uso | Alterado em | Sugestão |", "|---|---|---|---|"]
    for item in items[:SHOW]:
        name = display_source(item.source).replace("|", "\\|")
        lines.append(f"| {name} | {_when(item.last_use)} | {_when(item.modified)} | {item.suggestion} |")
    if len(items) > SHOW:
        lines.append(f"\n*E mais {len(items) - SHOW} documento(s): use `/revisar-base xlsx` para a lista inteira.*")
    lines += ["", "Abra o documento pelo nome em `/fontes`. Depois de corrigir, a base se atualiza sozinha "
              "(ou use `/reindexar`). Nada foi alterado nem apagado."]
    if exported:
        lines += ["", f"📊 Planilha salva em `{exported}`."]
    return "\n".join(lines)


def table(items: list[Item]) -> QueryResult:
    labels = {"avaliacao": "mais 👎 que 👍", "usado_antigo": "muito usado e antigo",
              "sem_uso": "sem uso", "antigo": "antigo e pouco usado"}
    rows = [(display_source(i.source), labels[i.reason], _when(i.last_use), _when(i.modified), i.uses,
             i.good, i.bad, i.suggestion) for i in items]
    return QueryResult(["Documento", "Motivo", "Último uso", "Alterado em", "Usos no período", "👍", "👎",
                        "Sugestão"], rows, False)
