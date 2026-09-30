"""Consulta às conversas salvas em `data/conversas/` (comando /historico).

Lista as conversas mais recentes ou busca um termo no conteúdo (sem acentos e
sem diferenciar maiúsculas), mostrando a primeira pergunta de cada conversa e
um link para abrir o arquivo .md no programa padrão.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from pathlib import Path

MAX_RESULTS = 15


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _first_question(text: str) -> str:
    match = re.search(r"### Usuário — [^\n]*\n\n(.+?)(?:\n\n###|\Z)", text, re.S)
    question = " ".join(match.group(1).split()) if match else "(sem perguntas)"
    return question if len(question) <= 90 else question[:90] + "…"


def _snippet(text: str, term: str, width: int = 60) -> str:
    flat = " ".join(text.split())
    pos = _normalize(flat).find(_normalize(term))
    if pos < 0:
        return ""
    start = max(0, pos - width)
    return ("…" if start else "") + flat[start:pos + len(term) + width] + "…"


def history_report(directory: Path, term: str = "", current: Path | None = None) -> str:
    files = sorted(directory.glob("*.md"), reverse=True) if directory.exists() else []
    if current is not None:  # a conversa atual não interessa na lista
        files = [f for f in files if f.resolve() != Path(current).resolve()]
    if not files:
        return ("Nenhuma conversa anterior salva ainda. O histórico fica em "
                f"`{directory}` (opção em Configurações → Geral).")

    term = term.strip()
    rows = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if term and _normalize(term) not in _normalize(text):
            continue
        rows.append((path, text))
        if len(rows) == MAX_RESULTS:
            break

    if not rows:
        return f"Nenhuma conversa anterior menciona **{term}**."
    title = (f"**Conversas que mencionam “{term}”**" if term
             else f"**Últimas {len(rows)} conversa(s)**")
    lines = [title + " — clique para abrir:", "", "| Quando | Primeira pergunta |", "|---|---|"]
    for path, text in rows:
        when = _when(path)
        detail = (_snippet(text, term) if term else _first_question(text)).replace("|", r"\|")
        link = f"[{when}]({path.resolve().as_uri()})"
        lines.append(f"| {link} | {detail} |")
    return "\n".join(lines)


def _when(path: Path) -> str:
    try:  # "2026-09-30_101500" ou "2026-09-30_101500_2" (duas no mesmo segundo)
        return datetime.strptime(path.stem[:17], "%Y-%m-%d_%H%M%S").strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return path.stem
