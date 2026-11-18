"""Consulta às conversas salvas em `data/conversas/` (comando /historico).

Lista as conversas mais recentes ou busca um termo no conteúdo (sem acentos e
sem diferenciar maiúsculas), mostrando a primeira pergunta de cada conversa e
um link para abrir o arquivo .md no programa padrão.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

from core import conversations

MAX_RESULTS = 15


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def answer_snippet(text: str, term: str = "", width: int = 160) -> str:
    """Um trecho de uma resposta do atendente/IA na conversa (o que já foi respondido sobre o tema)."""
    answers = re.findall(r"### (?:SupAux|Assistente) — [^\n]*\n\n(.+?)(?=\n\n### |\Z)", text, re.S)
    answers = [" ".join(a.split()) for a in answers if a.strip()]
    answers = [a for a in answers if not a.startswith(("⚠", "📚", "🌐", "💾"))]  # pula avisos do sistema
    if not answers:
        return ""
    chosen = next((a for a in answers if term and _normalize(term) in _normalize(a)), answers[0])
    return chosen if len(chosen) <= width else chosen[:width].rstrip() + "…"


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


_SINCE = re.compile(r"\s*\bdesde\s+(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\s*$", re.IGNORECASE)
_PERIOD_WORD = re.compile(r"\s*\b(hoje|ontem|semana|m[eê]s)\s*$", re.IGNORECASE)


def parse_period(term: str, today: date) -> tuple[str, date | None, date | None, str]:
    """Separa o período do fim do termo: (termo, de, até, rótulo). Sem período: (termo, None, None, '')."""
    since = _SINCE.search(term)
    if since:
        day, month = int(since.group(1)), int(since.group(2))
        year = int(since.group(3)) if since.group(3) else today.year
        try:
            start = date(year, month, day)
        except ValueError:
            return term, None, None, ""
        if not since.group(3) and start > today:  # "desde 20/12" em janeiro = ano passado
            start = start.replace(year=year - 1)
        return term[:since.start()].strip(), start, today, f"desde {start:%d/%m/%Y}"
    word = _PERIOD_WORD.search(term)
    if not word:
        return term, None, None, ""
    kind = word.group(1).lower().replace("ê", "e")
    rest = term[:word.start()].strip()
    if kind == "hoje":
        return rest, today, today, "hoje"
    if kind == "ontem":
        day = today - timedelta(days=1)
        return rest, day, day, "ontem"
    if kind == "semana":
        return rest, today - timedelta(days=6), today, "últimos 7 dias"
    return rest, today.replace(day=1), today, "este mês"


def _others(files: list, current) -> list:
    """Tira a conversa atual da lista (comparando pelo nome, que vale para arquivo e banco)."""
    if current is None:
        return files
    stem = getattr(current, "stem", None) or Path(current).stem
    return [f for f in files if f.stem != stem]


def history_report(directory: Path, term: str = "", current: Path | None = None,
                   today: date | None = None, **kwargs) -> str:
    directory = conversations.resolve(directory)
    files = sorted(directory.glob("*.md"), reverse=True) if directory.exists() else []
    files = _others(files, current)  # a conversa atual não interessa na lista
    if not files:
        return ("Nenhuma conversa anterior salva ainda. O histórico fica em "
                f"`{directory}` (opção em Configurações → Geral).")

    from core.report import _tag_words, active_seconds, describe_time, tags_of

    today = today or date.today()
    term, start, end, period = parse_period(term.strip(), today)
    words = term.split()
    wanted_tags = _tag_words(" ".join(w[1:] for w in words if w.startswith("#") and len(w) > 1))
    term = " ".join(w for w in words if not w.startswith("#"))
    rows = []
    matched, total = 0, 0  # com termo: todas as conversas encontradas entram no tempo total
    newest = oldest = None  # datas do primeiro e do último contato (pelo nome do arquivo)
    for path in files:
        if not term and not period and not wanted_tags and len(rows) == MAX_RESULTS:
            break
        stamp = _date_of(path)
        if period and (stamp is None or not start <= stamp <= end):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if term and _normalize(term) not in _normalize(text):
            continue
        if wanted_tags and not set(wanted_tags) <= set(tags_of(text)):
            continue
        seconds = active_seconds(text)
        matched, total = matched + 1, total + seconds
        if stamp:
            newest, oldest = newest or stamp, stamp
        if len(rows) < MAX_RESULTS:
            rows.append((path, text, seconds))

    tag_label = " ".join(f"#{t}" for t in wanted_tags)
    if not rows:
        if wanted_tags and not term:
            return f"Nenhuma conversa com a etiqueta **{tag_label}**" + (f" em **{period}**." if period else ".")
        if period and not term:
            return f"Nenhuma conversa em **{period}**."
        return f"Nenhuma conversa anterior menciona **{term}**" + (f" em **{period}**." if period else ".")
    when_label = f" ({period})" if period else ""
    with_tags = f" com {tag_label}" if wanted_tags else ""
    title = (f"**Conversas que mencionam “{term}”{with_tags}{when_label}**" if term
             else f"**Conversas{with_tags}{when_label}**" if wanted_tags
             else f"**Conversas de {period}**" if period
             else f"**Últimas {len(rows)} conversa(s)**")
    show_answer = kwargs.get("with_answer")
    head = "| Quando | Duração | Primeira pergunta |" + (" Resposta |" if show_answer else "")
    lines = [title + " — clique para abrir:", "", head, "|---|---|---|" + ("---|" if show_answer else "")]
    for path, text, seconds in rows:
        when = _when(path)
        detail = (_snippet(text, term) if term else _first_question(text)).replace("|", r"\|")
        link = f"[{when}]({path.resolve().as_uri()})"
        row = f"| {link} | {describe_time(seconds) if seconds else '—'} | {detail} |"
        if show_answer:
            row += f" {(answer_snippet(text, term) or '—').replace('|', chr(47))} |"
        lines.append(row)
    if (period or wanted_tags) and not term:
        more = f" (mostrando as {len(rows)} mais recentes)" if matched > len(rows) else ""
        scope = " ".join(p for p in (f"com {tag_label}" if wanted_tags else "", f"em {period}" if period else "") if p)
        lines.append(f"\n⏱ **Tempo de atendimento {scope}:** {describe_time(total)} em "
                     f"{matched} conversa(s){more}. Pausas de mais de 30 min não contam.")
    if term:
        if newest and oldest:
            ago = (today - newest).days
            when = "hoje" if ago == 0 else "ontem" if ago == 1 else f"há {ago} dias"
            first = f" · primeira em {oldest:%d/%m/%Y}" if matched > 1 else ""
            lines.append(f"\n📇 **Contato:** {matched} conversa(s){first} · última em {newest:%d/%m/%Y} ({when})")
        more = f" (mostrando as {len(rows)} mais recentes)" if matched > len(rows) else ""
        lines.append(f"\n⏱ **Tempo de atendimento com “{term}”:** {describe_time(total)} em "
                     f"{matched} conversa(s){more}. Pausas de mais de 30 min não contam.")
    return "\n".join(lines)


def _date_of(path: Path) -> date | None:
    try:
        return datetime.strptime(path.stem[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _when(path: Path) -> str:
    try:  # "2026-09-30_101500" ou "2026-09-30_101500_2" (duas no mesmo segundo)
        return datetime.strptime(path.stem[:17], "%Y-%m-%d_%H%M%S").strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return path.stem


# ------------------------- retomar / retenção -------------------------------- #
_STAMP = r"\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2}"
# o fim de uma mensagem é o cabeçalho da próxima ("### Quem — data hora"): respostas
# com títulos Markdown ("### Passos") não quebram a leitura
_ENTRY = re.compile(rf"### ([^\n]+?) — ({_STAMP})\n\n(.*?)(?=\n\n### [^\n]+? — {_STAMP}\n|\Z)", re.S)


def parse_conversation(path: Path) -> list[tuple[str, str, str]]:
    """Lê um arquivo de data/conversas de volta como [(hora, papel, texto), ...]."""
    text = path.read_text(encoding="utf-8")
    return [(stamp, who, body.strip()) for who, stamp, body in _ENTRY.findall(text)]


def recent_conversations(directory: Path, current: Path | None = None,
                         limit: int = 10) -> list[Path]:
    return _others(conversations.newest(directory, limit + 1), current)[:limit]


def continue_menu(directory: Path, current: Path | None = None) -> str:
    files = recent_conversations(directory, current)
    if not files:
        return "Nenhuma conversa anterior salva para retomar."
    lines = ["**Qual conversa retomar?** Use `/continuar <número>`:", "",
             "| Nº | Quando | Primeira pergunta |", "|---|---|---|"]
    for n, path in enumerate(files, 1):
        try:
            question = _first_question(path.read_text(encoding="utf-8")).replace("|", r"\|")
        except OSError:
            question = "(ilegível)"
        lines.append(f"| {n} | {_when(path)} | {question} |")
    return "\n".join(lines)


def purge_old(directory: Path, days: int, now: datetime | None = None) -> int:
    """Apaga conversas com mais de `days` dias (retenção/LGPD). 0 = nunca apaga."""
    directory = conversations.resolve(directory)
    if days <= 0 or not directory.exists():
        return 0
    limit = (now or datetime.now()).timestamp() - days * 86400
    removed = 0
    for path in directory.glob("*.md"):
        try:
            stamp = datetime.strptime(path.stem[:17], "%Y-%m-%d_%H%M%S").timestamp()
        except ValueError:
            continue  # arquivo que não segue o padrão: não é do SupAux, não mexe
        if stamp < limit:
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
    return removed
