"""Uso da base de conhecimento: quais documentos entram nas respostas (`/relatorio-base`).

Cada pergunta respondida com a base grava uma linha em `data/uso_base.jsonl` com os documentos
usados (ou nenhum, quando a base não tinha nada). Fica só neste computador, com a mesma
retenção do histórico. O relatório do mês cruza isso com as avaliações 👍/👎 (mesma pergunta,
mesmo dia) e com as lacunas, e mostra o que a base mais ajuda, o que nunca é usado e o que falta.
"""
from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from core import appdb, storage
from rag.retrieval import display_source

log = logging.getLogger(__name__)

USAGE_FILE = Path("data/uso_base.jsonl")
MAX_QUESTION = 300


def record(question: str, sources: list[str], path: Path | None = None, now: datetime | None = None,
           db=None) -> None:
    question = " ".join((question or "").split())
    if not question:
        return
    unique = list(dict.fromkeys(s for s in sources if s))
    entry = {"quando": (now or datetime.now()).isoformat(timespec="seconds"),
             "pergunta": question[:MAX_QUESTION], "fontes": unique}
    db = db or appdb.backend(path, USAGE_FILE)
    if db is not None:
        try:
            db.execute("INSERT INTO uso_base (analista, quando, pergunta, fontes) VALUES (%s, %s, %s, %s)",
                       (db.analyst, entry["quando"], entry["pergunta"], unique))
            return
        except appdb.AppDbError as exc:
            log.warning("Uso da base gravado em arquivo (banco indisponível): %s", exc)
    path = path or USAGE_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as exc:
        log.warning("Não foi possível registrar o uso da base: %s", exc)


def load(path: Path | None = None, db=None) -> list[dict]:
    db = db or appdb.backend(path, USAGE_FILE)
    entries: list[dict] = []
    if db is not None:
        try:
            rows = db.query("SELECT quando, pergunta, fontes FROM uso_base WHERE analista = %s "
                            "ORDER BY quando, id", (db.analyst,))
            entries = [{"quando": r["quando"].isoformat(timespec="seconds"), "pergunta": r["pergunta"],
                        "fontes": list(r["fontes"])} for r in rows]
        except appdb.AppDbError as exc:
            log.warning("Uso da base do banco indisponível: %s", exc)
    return entries + _load_file(path or USAGE_FILE)


def _load_file(path: Path) -> list[dict]:
    entries = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return entries
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and isinstance(entry.get("fontes"), list):
            entries.append(entry)
    return entries


def purge_old(days: int, path: Path | None = None, now: datetime | None = None, db=None) -> int:
    """Retenção: apaga registros com mais de `days` dias (0 = nunca)."""
    if days <= 0:
        return 0
    limit = ((now or datetime.now()) - timedelta(days=days)).isoformat()
    removed = 0
    db = db or appdb.backend(path, USAGE_FILE)
    if db is not None:
        try:
            removed += db.execute("DELETE FROM uso_base WHERE analista = %s AND quando < %s", (db.analyst, limit))
        except appdb.AppDbError as exc:
            log.warning("Retenção do uso da base não rodou: %s", exc)
    path = path or USAGE_FILE
    if not path.exists():
        return removed
    entries = _load_file(path)
    keep = [e for e in entries if str(e.get("quando", "")) >= limit]
    if len(keep) == len(entries):
        return removed
    tmp = path.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in keep), encoding="utf-8")
    tmp.replace(path)
    return removed + len(entries) - len(keep)


@storage.importer("uso da base")
def import_file(db, data_dir: Path) -> int:
    path = data_dir / USAGE_FILE.name
    if not storage.begin(db, path):
        return 0
    entries = _load_file(path)
    with db.transaction() as tx:
        for e in entries:
            tx.execute("INSERT INTO uso_base (analista, quando, pergunta, fontes) VALUES (%s, %s, %s, %s)",
                       (db.analyst, e.get("quando") or datetime.now().isoformat(timespec="seconds"),
                        str(e.get("pergunta", ""))[:MAX_QUESTION], [str(x) for x in e["fontes"]]))
    storage.finish(db, path)
    return len(entries)


def _norm(text: str) -> str:
    return " ".join(str(text or "").lower().split())[:MAX_QUESTION]


def document_stats(month: str, usage: list[dict], feedback: list[dict]) -> dict[str, dict]:
    """Por documento: usos no mês, 👍 e 👎 das respostas em que ele entrou, último uso."""
    votes: dict[tuple[str, str], list[str]] = {}
    for f in feedback:
        when = str(f.get("quando", ""))
        if when.startswith(month):
            votes.setdefault((when[:10], _norm(f.get("pergunta"))), []).append(f.get("avaliacao", ""))
    stats: dict[str, dict] = {}
    for entry in usage:
        when = str(entry.get("quando", ""))
        if not when.startswith(month):
            continue
        rated = votes.get((when[:10], _norm(entry.get("pergunta"))), [])
        for source in entry["fontes"]:
            row = stats.setdefault(source, {"usos": 0, "positivas": 0, "negativas": 0, "ultimo": ""})
            row["usos"] += 1
            row["positivas"] += rated.count("positiva")
            row["negativas"] += rated.count("negativa")
            row["ultimo"] = max(row["ultimo"], when)
    return stats


def unanswered(month: str, usage: list[dict]) -> Counter:
    return Counter(_norm(e.get("pergunta")) for e in usage
                   if str(e.get("quando", "")).startswith(month) and not e["fontes"])


def report(month: str, label: str, indexed: list[str], usage: list[dict], feedback: list[dict],
           gaps: list | None = None, exported: Path | None = None) -> str:
    stats = document_stats(month, usage, feedback)
    asked = [e for e in usage if str(e.get("quando", "")).startswith(month)]
    month_feedback = [f for f in feedback if str(f.get("quando", "")).startswith(month)]
    if not asked and not month_feedback:
        return (f"Nada registrado sobre a base em **{label}**. O relatório começa a contar a partir "
                "das próximas perguntas respondidas com a base.")
    good = sum(f.get("avaliacao") == "positiva" for f in month_feedback)
    bad = len(month_feedback) - good
    misses = unanswered(month, usage)
    unused = sorted(s for s in set(indexed) if s not in stats)
    lines = [f"## Base de conhecimento — {label}", "",
             "| Indicador | Valor |", "|---|---|",
             f"| Perguntas respondidas com a base | {len(asked) - sum(misses.values())} de {len(asked)} |",
             f"| Documentos na base | {len(set(indexed))} ({len(set(indexed)) - len(unused)} usados no mês) |",
             (f"| Avaliações | 👍 {good} · 👎 {bad} ({good * 100 // len(month_feedback)}% positivas) |"
              if month_feedback else "| Avaliações | nenhuma |"),
             f"| Lacunas abertas | {len(gaps or [])} |"]
    if stats:
        lines += ["", "**Documentos mais usados**", "", "| Documento | Usos | 👍 | 👎 |", "|---|---|---|---|"]
        top = sorted(stats.items(), key=lambda kv: (-kv[1]["usos"], kv[0]))[:10]
        lines += [f"| {display_source(s)} | {r['usos']} | {r['positivas']} | {r['negativas']} |" for s, r in top]
        worst = [(s, r) for s, r in stats.items() if r["negativas"] > r["positivas"]]
        if worst:
            names = ", ".join(display_source(s) for s, _ in sorted(worst, key=lambda kv: -kv[1]["negativas"])[:5])
            lines += ["", f"⚠ **Mais 👎 que 👍:** {names}. Vale revisar: podem estar desatualizados."]
    if misses:
        lines += ["", "**Perguntas sem nada na base** (as mais repetidas)", ""]
        lines += [f"- {q} ({n}×)" for q, n in misses.most_common(5)]
    if unused:
        shown = ", ".join(display_source(s) for s in unused[:15])
        more = f" e mais {len(unused) - 15}" if len(unused) > 15 else ""
        lines += ["", f"**Nunca usados no mês ({len(unused)}):** {shown}{more}. Confira se ainda servem "
                  "ou se precisam de um título/termos melhores para serem encontrados."]
    if gaps:
        lines += ["", "Veja as lacunas com `/lacunas` e crie o documento que falta com `/lacunas criar <nº>`."]
    if exported:
        lines += ["", f"📊 Planilha salva em `{exported}`."]
    else:
        lines += ["", "Para planilha: `/relatorio-base [mês] xlsx` (ou `csv`)."]
    return "\n".join(lines)


def table(month: str, indexed: list[str], usage: list[dict], feedback: list[dict]):
    """Uma linha por documento da base (usados e não usados), para `/exportar`-style planilha."""
    from tools.database_tools import QueryResult

    stats = document_stats(month, usage, feedback)
    rows = []
    for source in sorted(set(indexed) | set(stats), key=lambda s: (-stats.get(s, {}).get("usos", 0), s)):
        r = stats.get(source, {"usos": 0, "positivas": 0, "negativas": 0, "ultimo": ""})
        rows.append((display_source(source), r["usos"], r["positivas"], r["negativas"],
                     r["ultimo"].replace("T", " ")[:16], "sim" if source in indexed else "não (removido)"))
    return QueryResult(["Documento", "Usos no mês", "👍", "👎", "Último uso", "Na base hoje"], rows, False)
