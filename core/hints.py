"""Dicas que aparecem sozinhas no atendimento (sem IA, a partir do seu histórico).

- **Atendimento parecido:** na primeira pergunta de uma conversa, se você já atendeu algo muito
  parecido, o SupAux mostra quando foi e como retomar (`/continuar <data>`). `/parecidos` lista os
  mais próximos a qualquer momento.
- **Cliente recorrente:** quando a conversa cita um cliente das notas que já procurou o suporte duas
  vezes ou mais nos últimos 7 dias, avisa: pode ser o mesmo problema voltando. Com o banco do SupAux,
  conta também os contatos com colegas (só a quantidade, nunca o conteúdo).

As palavras são comparadas como nas lacunas (`knowledge_gaps.tokens`): sem acento, sem palavras comuns
e com os sinônimos do glossário.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta

from core import conversations
from core.history import _normalize, _when, parse_conversation
from core.knowledge_gaps import similarity, tokens

log = logging.getLogger(__name__)

SCAN = 300            # conversas mais recentes comparadas
MIN_SHOWN = 0.3       # /parecidos: semelhança mínima para entrar na lista
MIN_HINT = 0.5        # dica automática: só quando é bem parecido
RECURRING_DAYS = 7
RECURRING_MIN = 2     # contatos anteriores no período para avisar


def _questions(conv) -> list[str]:
    try:
        entries = parse_conversation(conv)
    except OSError:
        return []
    return [t for _, who, t in entries if who == "Usuário" and t.strip() and not t.strip().startswith("/")]


def similar(question: str, directory, current=None, glossary=None, limit: int = 5,
            min_score: float = MIN_SHOWN) -> list[tuple[float, object, str]]:
    """[(semelhança, conversa, primeira pergunta)] das suas conversas parecidas, as mais próximas primeiro."""
    wanted = tokens(question, glossary)
    if len(wanted) < 2:
        return []
    current_stem = getattr(current, "stem", None)
    found = []
    for conv in conversations.newest(directory, SCAN):
        if conv.stem == current_stem:
            continue
        asked = _questions(conv)
        if not asked:
            continue
        score = similarity(wanted, tokens(" ".join(asked), glossary))
        if score >= min_score:
            found.append((score, conv, " ".join(asked[0].split())))
    found.sort(key=lambda f: (-f[0], f[1].name))
    return found[:limit]


def _short(text: str, size: int = 90) -> str:
    return text if len(text) <= size else text[:size].rstrip() + "…"


def similar_hint(question: str, directory, current=None, glossary=None) -> str:
    best = similar(question, directory, current, glossary, limit=1, min_score=MIN_HINT)
    if not best:
        return ""
    _, conv, first = best[0]
    return (f"💡 *Parecido com um atendimento seu de {_when(conv)}: “{_short(first)}”. "
            f"Retome com `/continuar {conv.stem}` ou veja outros com `/parecidos`.*")


def similar_command(arg: str, directory, current=None, glossary=None, transcript=None) -> str:
    """`/parecidos [texto]`: sem texto, usa as perguntas desta conversa."""
    question = arg.strip()
    if not question and transcript:
        question = " ".join(t for _, who, t in transcript
                            if who == "Usuário" and t.strip() and not t.strip().startswith("/"))
    if not question:
        return ("Uso: `/parecidos <descrição do problema>` — ou, no meio de um atendimento, só `/parecidos` "
                "para comparar com as perguntas desta conversa.")
    found = similar(question, directory, current, glossary)
    if not found:
        return "Não encontrei atendimentos seus parecidos com isso (entre as últimas conversas)."
    lines = ["**Atendimentos parecidos** (os mais próximos primeiro):", "",
             "| Quando | Primeira pergunta | Semelhança | Retomar |", "|---|---|---|---|"]
    for score, conv, first in found:
        lines.append(f"| {_when(conv)} | {_short(first).replace('|', '/')} | {round(score * 100)}% "
                     f"| `/continuar {conv.stem}` |")
    return "\n".join(lines)


def contacts(client: str, directory, current=None, today: date | None = None,
             days: int = RECURRING_DAYS, db=None) -> tuple[list[date], int]:
    """(datas das suas conversas que citam o cliente, nº de conversas de colegas) nos últimos `days` dias."""
    today = today or date.today()
    key = _normalize(client)
    current_stem = getattr(current, "stem", None)
    mine: list[date] = []
    for offset in range(days):
        day = today - timedelta(days=offset)
        for conv in conversations.newest(directory, 200, f"{day:%Y-%m-%d}_*.md"):
            if conv.stem == current_stem:
                continue
            try:
                if key in _normalize(conv.read_text(encoding="utf-8")):
                    mine.append(day)
            except OSError:
                continue
    colleagues = 0
    if db is not None:
        from core import appdb

        since = datetime.combine(today - timedelta(days=days - 1), datetime.min.time())
        try:
            colleagues = int(db.scalar("SELECT count(*) FROM conversas WHERE analista <> %s AND iniciada >= %s "
                                       "AND texto ILIKE %s", (db.analyst, since, f"%{client}%")) or 0)
        except appdb.AppDbError as exc:
            log.warning("Contatos da equipe indisponíveis: %s", exc)
    return sorted(mine, reverse=True), colleagues


def recurring_hint(client: str, directory, current=None, today: date | None = None, db=None) -> str:
    mine, colleagues = contacts(client, directory, current, today, db=db)
    total = len(mine) + colleagues
    if total < RECURRING_MIN:
        return ""
    parts = []
    if mine:
        dates = sorted({d for d in mine}, reverse=True)
        parts.append("com você em " + ", ".join(f"{d:%d/%m}" for d in dates[:3]))
    if colleagues:
        parts.append(f"{colleagues} com colegas")
    return (f"📇 *Atenção: **{client}** já procurou o suporte {total} vez(es) nos últimos {RECURRING_DAYS} dias "
            f"({'; '.join(parts)}). Pode ser o mesmo problema voltando: veja `/cliente {client}`.*")


def stem_of(arg: str) -> str | None:
    """'2026-11-17_100000' (ou com _2 no fim) se o argumento for o nome de uma conversa."""
    text = arg.strip().removesuffix(".md")
    return text if re.fullmatch(r"\d{4}-\d{2}-\d{2}_\d{6}(?:_\d+)?", text) else None


def find_conversation(stem: str, directory):
    found = conversations.newest(directory, 1, f"{stem}.md")
    return found[0] if found else None

