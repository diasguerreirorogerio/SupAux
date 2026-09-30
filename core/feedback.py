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

log = logging.getLogger(__name__)

FEEDBACK_FILE = Path("data/feedback.jsonl")


def record_feedback(question: str, answer: str, positive: bool,
                    path: Path = FEEDBACK_FILE) -> bool:
    entry = {
        "quando": datetime.now().isoformat(timespec="seconds"),
        "avaliacao": "positiva" if positive else "negativa",
        "pergunta": question[:2000],
        "resposta": answer[:4000],
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as exc:
        log.warning("Não foi possível registrar a avaliação: %s", exc)
        return False
    return True


def load_feedback(path: Path = FEEDBACK_FILE) -> list[dict]:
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


def feedback_report(path: Path = FEEDBACK_FILE, last: int = 10) -> str:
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
