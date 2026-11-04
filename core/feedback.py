"""Avaliação das respostas (👍/👎) para descobrir lacunas na base de conhecimento.

Cada avaliação vira uma linha JSON em `data/feedback.jsonl`. O comando `/feedback`
mostra o saldo e as perguntas com avaliação negativa — candidatas a ganhar um
documento novo na base ou uma consulta salva.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

from core import appdb, storage

log = logging.getLogger(__name__)

FEEDBACK_FILE = Path("data/feedback.jsonl")


def record_feedback(question: str, answer: str, positive: bool,
                    path: Path | None = None, db=None) -> bool:
    """Grava a avaliação no banco do SupAux (se houver e o caminho não foi escolhido) ou no arquivo."""
    entry = {
        "quando": datetime.now().isoformat(timespec="seconds"),
        "avaliacao": "positiva" if positive else "negativa",
        "pergunta": question[:2000],
        "resposta": answer[:4000],
    }
    db = db or appdb.backend(path, FEEDBACK_FILE)
    if db is not None:
        try:
            db.execute("INSERT INTO avaliacoes (analista, maquina, quando, avaliacao, pergunta, resposta) "
                       "VALUES (%s, %s, %s, %s, %s, %s)",
                       (db.analyst, db.machine, entry["quando"], entry["avaliacao"],
                        entry["pergunta"], entry["resposta"]))
            return True
        except appdb.AppDbError as exc:
            log.warning("Avaliação gravada em arquivo (banco indisponível): %s", exc)
    path = path or FEEDBACK_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as exc:
        log.warning("Não foi possível registrar a avaliação: %s", exc)
        return False
    return True


def load_feedback(path: Path | None = None, db=None) -> list[dict]:
    db = db or appdb.backend(path, FEEDBACK_FILE)
    entries: list[dict] = []
    if db is not None:
        try:
            rows = db.query("SELECT quando, avaliacao, pergunta, resposta FROM avaliacoes "
                            "WHERE analista = %s ORDER BY quando, id", (db.analyst,))
            entries = [{"quando": r["quando"].isoformat(timespec="seconds"), "avaliacao": r["avaliacao"],
                        "pergunta": r["pergunta"], "resposta": r["resposta"]} for r in rows]
        except appdb.AppDbError as exc:
            log.warning("Avaliações do banco indisponíveis: %s", exc)
    return entries + _load_file(path or FEEDBACK_FILE)


def _load_file(path: Path) -> list[dict]:
    entries = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return entries
    for line in lines:
        try:
            entries.append(json.loads(line))
        except ValueError:
            continue  # linha corrompida não impede o relatório
    return entries


@storage.importer("avaliações")
def import_file(db, data_dir: Path) -> int:
    path = data_dir / FEEDBACK_FILE.name
    if not storage.begin(db, path):
        return 0
    entries = _load_file(path)
    with db.transaction() as tx:
        for e in entries:
            tx.execute("INSERT INTO avaliacoes (analista, maquina, quando, avaliacao, pergunta, resposta) "
                       "VALUES (%s, %s, %s, %s, %s, %s)",
                       (db.analyst, db.machine, e.get("quando") or datetime.now().isoformat(timespec="seconds"),
                        e.get("avaliacao", "negativa"), str(e.get("pergunta", ""))[:2000],
                        str(e.get("resposta", ""))[:4000]))
    storage.finish(db, path)
    return len(entries)


def feedback_report(path: Path | None = None, last: int = 10) -> str:
    entries = load_feedback(path)
    if not entries:
        return "Nenhuma avaliação registrada ainda. Use 👍/👎 abaixo das respostas."
    good = sum(e.get("avaliacao") == "positiva" for e in entries)
    bad = [e for e in entries if e.get("avaliacao") == "negativa"]
    lines = [f"**Avaliações:** 👍 {good} · 👎 {len(bad)} "
             f"({good * 100 // len(entries)}% positivas)"]
    if bad:
        lines += ["", "**Perguntas mal respondidas (mais recentes)** — candidatas a novos "
                  "documentos na base:", "", "| Quando | Pergunta |", "|---|---|"]
        for e in reversed(bad[-last:]):
            question = " ".join(str(e.get("pergunta", "")).split())[:150].replace("|", "\\|")
            lines.append(f"| {str(e.get('quando', ''))[:16].replace('T', ' ')} | {question} |")
    return "\n".join(lines)
