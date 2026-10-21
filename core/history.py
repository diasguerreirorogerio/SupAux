"""Consulta às conversas salvas em `data/conversas/` (comando /historico).

Lista as conversas mais recentes ou busca um termo no conteúdo (sem acentos e
sem diferenciar maiúsculas), mostrando a primeira pergunta de cada conversa e
um link para abrir o arquivo .md no programa padrão.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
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


def history_report(directory: Path, term: str = "", current: Path | None = None,
                   today: date | None = None) -> str:
    files = sorted(directory.glob("*.md"), reverse=True) if directory.exists() else []
    if current is not None:  # a conversa atual não interessa na lista
        files = [f for f in files if f.resolve() != Path(current).resolve()]
    if not files:
        return ("Nenhuma conversa anterior salva ainda. O histórico fica em "
                f"`{directory}` (opção em Configurações → Geral).")

    from core.report import active_seconds, describe_time

    term = term.strip()
    rows = []
    matched, total = 0, 0  # com termo: todas as conversas encontradas entram no tempo total
    newest = oldest = None  # datas do primeiro e do último contato (pelo nome do arquivo)
    for path in files:
        if not term and len(rows) == MAX_RESULTS:
            break
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if term and _normalize(term) not in _normalize(text):
            continue
        seconds = active_seconds(text)
        matched, total = matched + 1, total + seconds
        stamp = _date_of(path)
        if stamp:
            newest, oldest = newest or stamp, stamp
        if len(rows) < MAX_RESULTS:
            rows.append((path, text, seconds))

    if not rows:
        return f"Nenhuma conversa anterior menciona **{term}**."
    title = (f"**Conversas que mencionam “{term}”**" if term
             else f"**Últimas {len(rows)} conversa(s)**")
    lines = [title + " — clique para abrir:", "", "| Quando | Duração | Primeira pergunta |", "|---|---|---|"]
    for path, text, seconds in rows:
        when = _when(path)
        detail = (_snippet(text, term) if term else _first_question(text)).replace("|", r"\|")
        link = f"[{when}]({path.resolve().as_uri()})"
        lines.append(f"| {link} | {describe_time(seconds) if seconds else '—'} | {detail} |")
    if term:
        if newest and oldest:
            ago = ((today or date.today()) - newest).days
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
    files = sorted(directory.glob("*.md"), reverse=True) if directory.exists() else []
    if current is not None:
        files = [f for f in files if f.resolve() != Path(current).resolve()]
    return files[:limit]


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
