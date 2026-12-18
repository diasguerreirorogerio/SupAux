"""Relatório do mês (`/relatorio [mês]`) a partir dos dados locais do SupAux.

Junta o histórico de conversas (`data/conversas`), as avaliações 👍/👎
(`data/feedback.jsonl`), o consumo de tokens (`data/usage.json`) e as soluções
salvas na base (`<base>/solucoes`). Nada sai do computador.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from core import conversations as conv_store
from core import satisfaction
from core.feedback import FEEDBACK_FILE, load_feedback
from core.usage import USAGE_FILE, UsageTracker

HISTORY_DIR = Path("data/conversas")
MONTHS = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
          "setembro", "outubro", "novembro", "dezembro"]
_USER_MSG = re.compile(r"### Usuário — [^\n]*\n\n(.*?)(?=\n\n### |\Z)", re.S)
_STAMP = re.compile(r"^### [^\n]*? — (\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2})$", re.M)
IDLE_GAP = timedelta(minutes=30)  # pausa maior que isso não conta como atendimento
_MONTH_ARG = re.compile(r"^(?:(\d{1,2})[/-](\d{4})|(\d{4})-(\d{1,2}))$")


def parse_month(arg: str, now: datetime | None = None) -> str:
    """'' = mês atual; 'anterior'; '09/2026', '9-2026' ou '2026-09'; 'setembro' (deste ano)."""
    now = now or datetime.now()
    arg = arg.strip().lower()
    if not arg or arg in ("atual", "este"):
        return f"{now:%Y-%m}"
    if arg in ("anterior", "passado", "ultimo", "último"):
        year, month = (now.year, now.month - 1) if now.month > 1 else (now.year - 1, 12)
        return f"{year:04d}-{month:02d}"
    if arg in MONTHS or arg == "marco":
        return f"{now.year:04d}-{MONTHS.index(arg.replace('marco', 'março')) + 1:02d}"
    match = _MONTH_ARG.match(arg)
    if match:
        month = int(match.group(1) or match.group(4))
        year = int(match.group(2) or match.group(3))
        if 1 <= month <= 12:
            return f"{year:04d}-{month:02d}"
    raise ValueError(f"não entendi o mês `{arg}` (use `09/2026`, `setembro` ou `anterior`)")


def _label(key: str) -> str:
    year, month = key.split("-")
    return f"{MONTHS[int(month) - 1]} de {year}"


month_label = _label  # "novembro de 2026" (usado também pelo relatório automático)


def active_seconds(text: str, gap: timedelta = IDLE_GAP) -> int:
    """Tempo de atendimento de uma conversa: soma os trechos entre mensagens, sem as pausas longas.

    Uma conversa esquecida aberta (pergunta às 9h, outra às 15h) não vira 6 horas de atendimento."""
    stamps = []
    for raw in _STAMP.findall(text):
        try:
            stamps.append(datetime.strptime(raw, "%d/%m/%Y %H:%M:%S"))
        except ValueError:
            continue
    total = timedelta()
    for before, after in zip(stamps, stamps[1:]):
        step = after - before
        if timedelta() <= step <= gap:
            total += step
    return int(total.total_seconds())


def describe_time(seconds: int) -> str:
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02d} min"


def _durations(paths: list[Path]) -> list[int]:
    out = []
    for path in paths:
        try:
            seconds = active_seconds(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        if seconds > 0:  # conversa de uma mensagem só não tem duração
            out.append(seconds)
    return out


def goal_line(paths: list[Path], goal_minutes: int) -> str:
    """"14 de 20 (70%) em até 20 min" — atendimentos dentro da meta de tempo ('' sem meta ou sem dados)."""
    durations = _durations(paths)
    if goal_minutes <= 0 or not durations:
        return ""
    inside = sum(1 for s in durations if s <= goal_minutes * 60)
    return f"{inside} de {len(durations)} ({round(100 * inside / len(durations))}%) em até {goal_minutes} min"


def deadline_line(paths: list[Path], client_goals: dict[str, int] | None) -> str:
    """"4 de 5 (80%) dentro do prazo do cliente" — só os atendimentos de clientes com prazo próprio."""
    if not client_goals:
        return ""
    names = list(client_goals)
    inside = total = 0
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        client = client_of(text, names)
        seconds = active_seconds(text)
        if not client or seconds <= 0:
            continue
        total += 1
        inside += seconds <= client_goals[client] * 60
    if not total:
        return ""
    return f"{inside} de {total} ({round(100 * inside / total)}%) dentro do prazo próprio do cliente"


def time_line(paths: list[Path]) -> str:
    durations = _durations(paths)
    if not durations:
        return "nenhum medido"
    ordered = sorted(durations)
    median = ordered[len(ordered) // 2] if len(ordered) % 2 else (ordered[len(ordered) // 2 - 1] + ordered[len(ordered) // 2]) // 2
    return (f"{describe_time(sum(durations))} no total · média {describe_time(sum(durations) // len(durations))} · "
            f"mediana {describe_time(median)} · mais longo {describe_time(ordered[-1])}")


def _norm(text: str) -> str:
    return " ".join(str(text or "").lower().split())


def client_of(text: str, names: list[str] | None) -> str:
    """O cliente citado pelo atendente na conversa (o nome mais específico), ou ''."""
    if not names:
        return ""
    from core.notes import find_clients

    asked = " ".join(m for m in _USER_MSG.findall(text) if not m.strip().startswith("/"))
    found = find_clients(asked, names, limit=1)
    return found[0] if found else ""


def top_clients(paths: list[Path], names: list[str] | None, limit: int = 5) -> list[tuple[str, int, int]]:
    """(cliente, segundos, atendimentos) dos que mais tomaram tempo."""
    totals: dict[str, list[int]] = {}
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        client = client_of(text, names)
        if client:
            row = totals.setdefault(client, [0, 0])
            row[0] += active_seconds(text)
            row[1] += 1
    ranked = sorted(totals.items(), key=lambda kv: (-kv[1][0], -kv[1][1], kv[0]))
    return [(name, secs, count) for name, (secs, count) in ranked[:limit]]


def conversations_table(key: str, history_dir: Path = HISTORY_DIR, feedback_file: Path = FEEDBACK_FILE,
                        client_names: list[str] | None = None, paths: list[Path] | None = None):
    """Uma linha por atendimento do mês (para planilha): data, início, duração, perguntas, 👍/👎."""
    history_dir = conv_store.resolve(history_dir)
    from tools.database_tools import QueryResult

    votes: dict[tuple[str, str], list[str]] = {}
    for entry in load_feedback(feedback_file):
        when = str(entry.get("quando", ""))
        if paths is not None or when.startswith(key):
            votes.setdefault((when[:10], _norm(entry.get("pergunta"))), []).append(entry.get("avaliacao", ""))
    rows = []
    if paths is None:
        paths = sorted(history_dir.glob(f"{key}-*.md")) if history_dir.exists() else []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        stamps = _STAMP.findall(text)
        start = stamps[0][11:16] if stamps else ""
        asked = [m.strip() for m in _USER_MSG.findall(text) if m.strip() and not m.strip().startswith("/")]
        day = path.name[:10]
        rated = [v for q in asked for v in votes.get((day, _norm(q)), [])]
        first = asked[0].splitlines()[0][:200] if asked else ""
        rows.append((f"{day[8:10]}/{day[5:7]}/{day[:4]}", start, round(active_seconds(text) / 60, 1), len(asked),
                     rated.count("positiva"), rated.count("negativa"), client_of(text, client_names),
                     ", ".join(tags_of(text)), first, path.name))
    return QueryResult(["Data", "Início", "Minutos", "Perguntas", "👍", "👎", "Cliente", "Etiquetas",
                        "Primeira pergunta", "Arquivo"], rows, False)


def week_days(now: datetime, weeks_back: int = 0) -> list[str]:
    """Os 7 dias (AAAA-MM-DD) que terminam hoje (0) ou uma semana antes (1)."""
    last = now.date() - timedelta(days=7 * weeks_back)
    return [(last - timedelta(days=n)).isoformat() for n in range(6, -1, -1)]


def _week_label(days: list[str]) -> str:
    first, last = days[0], days[-1]
    return f"{first[8:10]}/{first[5:7]} a {last[8:10]}/{last[5:7]}/{last[:4]}"


def period_paths(history_dir: Path, days: list[str]) -> list[Path]:
    history_dir = conv_store.resolve(history_dir)
    wanted = set(days)
    return sorted(p for p in history_dir.glob("*.md") if p.name[:10] in wanted) if history_dir.exists() else []


def _tag_words(text: str) -> list[str]:
    return [w.strip("#,;.").lower() for w in text.split() if w.strip("#,;.")]


def tags_from_messages(messages: list[str]) -> list[str]:
    """Etiquetas de uma conversa a partir dos comandos `/etiqueta` e `/encerrar` (na ordem; `remover` tira)."""
    tags: list[str] = []
    for msg in messages:
        cmd, _, arg = msg.strip().partition(" ")
        if cmd.lower() not in ("/etiqueta", "/encerrar"):
            continue
        words = _tag_words(arg)
        if words and words[0] in ("remover", "tirar", "-"):
            tags = [t for t in tags if t not in words[1:]]
        else:
            tags += [w for w in words if w not in tags]
    return tags


def tags_of(text: str) -> list[str]:
    return tags_from_messages(_USER_MSG.findall(text))


def tag_counts(conversations: list[Path]) -> tuple[Counter, Counter]:
    """(conversas por etiqueta, segundos de atendimento por etiqueta)."""
    counts: Counter[str] = Counter()
    seconds: Counter[str] = Counter()
    for path in conversations:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for tag in tags_of(text):
            counts[tag] += 1
            seconds[tag] += active_seconds(text)
    return counts, seconds


def tag_line(conversations: list[Path]) -> str:
    """"Etiquetas: urgente 5 (1 h 10 min), nf-e 3 (40 min)" — as 8 mais usadas."""
    counts, seconds = tag_counts(conversations)
    if not counts:
        return ""
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
    return "**Etiquetas:** " + ", ".join(
        f"{tag} {n}" + (f" ({describe_time(seconds[tag])})" if seconds[tag] else "") for tag, n in top)


WEEKDAYS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
_FILE_STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2})_(\d{2})\d{4}")


def busiest_lines(conversations: list[Path]) -> list[str]:
    """Horários e dias da semana com mais atendimentos (pelo início de cada conversa)."""
    hours: Counter[int] = Counter()
    weekdays: Counter[int] = Counter()
    for path in conversations:
        found = _FILE_STAMP.match(path.name)
        if not found:
            continue
        try:
            day = datetime.strptime(found[1], "%Y-%m-%d")
        except ValueError:
            continue
        hours[int(found[2])] += 1
        weekdays[day.weekday()] += 1
    if sum(hours.values()) < 3:  # com 1 ou 2 atendimentos não há "pico" para mostrar
        return []
    top = sorted(hours.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    lines = ["**Horários de mais movimento:** " + ", ".join(f"{h}h–{h + 1}h ({n})" for h, n in top)]
    peak = max(weekdays.values())
    days = [f"**{WEEKDAYS[d]} {n}**" if n == peak else f"{WEEKDAYS[d]} {n}" for d, n in sorted(weekdays.items())]
    lines.append("**Atendimentos por dia da semana:** " + " · ".join(days))
    return lines


def _previous_month(key: str) -> str:
    year, month = (int(n) for n in key.split("-"))
    return f"{year - 1:04d}-12" if month == 1 else f"{year:04d}-{month - 1:02d}"


def period_numbers(conversations: list[Path], feedback: list[dict]) -> dict:
    """Os números que entram na comparação com o período anterior."""
    durations = _durations(conversations)
    good = sum(e.get("avaliacao") == "positiva" for e in feedback)
    return {"atendimentos": len(conversations),
            "media": sum(durations) // len(durations) if durations else None,
            "positivas": round(100 * good / len(feedback)) if feedback else None}


def _arrow(delta: float, unit: str = "") -> str:
    if not delta:
        return "= igual"
    return f"{'▲' if delta > 0 else '▼'} {abs(delta):g}{unit}"


def comparison_line(current: dict, previous: dict, previous_label: str) -> str:
    """"Comparado com setembro: atendimentos 12 (▲ 3) · tempo médio 14 min (▼ 2 min) · ...", ou ''."""
    if not previous["atendimentos"] and previous["positivas"] is None:
        return ""
    parts = [f"atendimentos {current['atendimentos']} ({_arrow(current['atendimentos'] - previous['atendimentos'])})"]
    if current["media"] is not None and previous["media"] is not None:
        delta = round(current["media"] / 60) - round(previous["media"] / 60)
        parts.append(f"tempo médio {describe_time(current['media'])} ({_arrow(delta, ' min')})")
    if current["positivas"] is not None and previous["positivas"] is not None:
        parts.append(f"avaliações positivas {current['positivas']}% "
                     f"({_arrow(current['positivas'] - previous['positivas'], ' pp')})")
    return f"**Comparado com {previous_label}:** " + " · ".join(parts)


def monthly_report(key: str, history_dir: Path = HISTORY_DIR,
                   feedback_file: Path = FEEDBACK_FILE, usage_file: Path = USAGE_FILE,
                   kb_dir: Path | None = None, client_names: list[str] | None = None,
                   goal_minutes: int = 0, satisfaction_entries: list[dict] | None = None,
                   client_goals: dict[str, int] | None = None) -> str:
    """`satisfaction_entries`: notas de `/satisfacao` (todas; o relatório filtra o mês).
    `client_goals`: {cliente: minutos} dos clientes com prazo próprio (`/prazo`)."""
    history_dir = conv_store.resolve(history_dir)
    conversations = sorted(history_dir.glob(f"{key}-*.md")) if history_dir.exists() else []
    feedback = [e for e in load_feedback(feedback_file) if str(e.get("quando", "")).startswith(key)]
    solutions = []
    if kb_dir is not None and (Path(kb_dir) / "solucoes").exists():
        solutions = sorted((Path(kb_dir) / "solucoes").glob(f"{key}-*.md"))
    before = _previous_month(key)
    previous = period_numbers(sorted(history_dir.glob(f"{before}-*.md")) if history_dir.exists() else [],
                              [e for e in load_feedback(feedback_file) if str(e.get("quando", "")).startswith(before)])
    return _period_report(_label(key), conversations, feedback, solutions,
                          UsageTracker(usage_file).month(key), client_names, (previous, _label(before)),
                          goal_minutes, satisfaction.in_period(satisfaction_entries or [], key), client_goals)


def weekly_report(days: list[str], history_dir: Path = HISTORY_DIR, feedback_file: Path = FEEDBACK_FILE,
                  kb_dir: Path | None = None, client_names: list[str] | None = None,
                  goal_minutes: int = 0, satisfaction_entries: list[dict] | None = None,
                  client_goals: dict[str, int] | None = None) -> str:
    """`/relatorio semana`: os mesmos números do mês, para 7 dias (sem o uso da IA, contado por mês)."""
    history_dir = conv_store.resolve(history_dir)
    wanted = set(days)
    feedback = [e for e in load_feedback(feedback_file) if str(e.get("quando", ""))[:10] in wanted]
    solutions = []
    if kb_dir is not None and (Path(kb_dir) / "solucoes").exists():
        solutions = sorted(p for p in (Path(kb_dir) / "solucoes").glob("*.md") if p.name[:10] in wanted)
    before_days = [(datetime.fromisoformat(d) - timedelta(days=7)).date().isoformat() for d in days]
    before = set(before_days)
    previous = period_numbers(period_paths(history_dir, before_days),
                              [e for e in load_feedback(feedback_file) if str(e.get("quando", ""))[:10] in before])
    return _period_report(f"semana de {_week_label(days)}", period_paths(history_dir, days), feedback,
                          solutions, None, client_names, (previous, f"a semana anterior ({_week_label(before_days)})"),
                          goal_minutes, satisfaction.in_period(satisfaction_entries or [], days=wanted),
                          client_goals)


def highlights(current: dict, previous: dict | None, tags: Counter, goal_minutes: int = 0,
               inside_goal: tuple[int, int] | None = None, bad: int = 0, total_rated: int = 0) -> list[str]:
    """Frases curtas sobre o que mudou ou chama atenção no período ('' sem nada relevante).

    `current`/`previous`: saída de `period_numbers`. `tags`: conversas por etiqueta. `inside_goal`:
    (dentro da meta, total). Só aparece o que passa de um limite, para o bloco não virar ruído."""
    out: list[str] = []
    if previous and previous.get("atendimentos") and current.get("atendimentos"):
        before, now = previous["atendimentos"], current["atendimentos"]
        change = round(100 * (now - before) / before)
        if abs(change) >= 25 and max(now, before) >= 4:
            out.append(f"{'📈' if change > 0 else '📉'} O volume de atendimentos "
                       f"{'subiu' if change > 0 else 'caiu'} {abs(change)}% ({before} → {now}).")
    if previous and current.get("media") is not None and previous.get("media") is not None:
        delta = round(current["media"] / 60) - round(previous["media"] / 60)
        if abs(delta) >= 3:
            out.append(f"⏱ O tempo médio por atendimento {'subiu' if delta > 0 else 'caiu'} {abs(delta)} min "
                       f"({describe_time(previous['media'])} → {describe_time(current['media'])}).")
    if tags and current.get("atendimentos", 0) >= 4:
        name, count = tags.most_common(1)[0]
        share = round(100 * count / current["atendimentos"])
        if share >= 40:
            out.append(f"🏷 **{name}** está em {share}% dos atendimentos ({count} de {current['atendimentos']}): "
                       "vale um documento ou um roteiro para esse assunto.")
    if goal_minutes and inside_goal and inside_goal[1] >= 4:
        inside, total = inside_goal
        share = round(100 * inside / total)
        if share < 60:
            out.append(f"🎯 Só {share}% dos atendimentos ficaram dentro da meta de {goal_minutes} min.")
    if total_rated >= 5 and bad * 100 // total_rated >= 30:
        out.append(f"👎 {bad * 100 // total_rated}% das avaliações foram negativas: veja `/feedback` e `/lacunas`.")
    return out


def _period_report(label: str, conversations: list[Path], feedback: list[dict], solutions: list[Path],
                   tokens, client_names: list[str] | None, previous: tuple[dict, str] | None = None,
                   goal_minutes: int = 0, rated: list[dict] | None = None,
                   client_goals: dict[str, int] | None = None) -> str:
    questions = 0
    commands: Counter[str] = Counter()
    queries: Counter[str] = Counter()
    days: set[str] = set()
    for path in conversations:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        days.add(path.name[:10])
        for msg in _USER_MSG.findall(text):
            msg = msg.strip()
            if msg.startswith("/"):
                cmd, _, arg = msg.partition(" ")
                commands[cmd.lower()] += 1
                if cmd.lower() == "/rodar" and arg.split():
                    queries[arg.split()[0]] += 1
            elif msg:
                questions += 1

    good = sum(e.get("avaliacao") == "positiva" for e in feedback)
    bad = len(feedback) - good
    if not conversations and not feedback and not (tokens and tokens.requests) and not solutions:
        return (f"Nada registrado em **{label}**. O relatório usa o histórico de "
                "conversas (ligado em Configurações → Geral), as avaliações 👍/👎 e o uso da IA.")

    lines = [f"## Relatório de {label}", "",
             "| Indicador | Valor |", "|---|---|",
             f"| Atendimentos (conversas) | {len(conversations)} em {len(days)} dia(s) |",
             f"| Perguntas à IA/base | {questions} |",
             f"| Tempo de atendimento | {time_line(conversations)} |",
             *([f"| Dentro da meta | {goal_line(conversations, goal_minutes)} |"]
               if goal_line(conversations, goal_minutes) else []),
             *([f"| Prazo por cliente | {deadline_line(conversations, client_goals)} |"]
               if deadline_line(conversations, client_goals) else []),
             f"| Comandos usados | {sum(commands.values())} |"]
    if feedback:
        lines.append(f"| Avaliações | 👍 {good} · 👎 {bad} ({good * 100 // len(feedback)}% positivas) |")
    else:
        lines.append("| Avaliações | nenhuma |")
    if rated:
        lines.append(f"| Satisfação do cliente | {satisfaction.summary(rated)} |")
    lines.append(f"| Soluções salvas na base | {len(solutions)} |")
    if tokens is not None:
        lines.append(f"| Uso da IA | {tokens.describe()} |")
    current = period_numbers(conversations, feedback)
    if previous is not None:
        compared = comparison_line(current, *previous)
        if compared:
            lines += ["", compared]
    durations = _durations(conversations)
    standout = highlights(
        current, previous[0] if previous else None, tag_counts(conversations)[0], goal_minutes,
        (sum(1 for s in durations if s <= goal_minutes * 60), len(durations)) if goal_minutes and durations else None,
        bad, len(feedback))
    if rated and satisfaction.highlight(rated):
        standout.append(satisfaction.highlight(rated))
    if standout:
        lines += ["", "**Destaques**", ""] + [f"- {item}" for item in standout]
    busy = busiest_lines(conversations)
    if busy:
        lines += [""] + busy
    tagged = tag_line(conversations)
    if tagged:
        lines += ["", tagged]
    clients = top_clients(conversations, client_names)
    if clients:
        top = ", ".join(f"{name} ({describe_time(secs)} em {count} atendimento(s))" for name, secs, count in clients)
        lines += ["", f"**Clientes com mais tempo de atendimento:** {top}"]
    if commands:
        top = ", ".join(f"`{c}` ({n})" for c, n in commands.most_common(5))
        lines += ["", f"**Comandos mais usados:** {top}"]
    if queries:
        top = ", ".join(f"`{q}` ({n})" for q, n in queries.most_common(5))
        lines += ["", f"**Consultas salvas mais usadas:** {top}"]
    if bad:
        lines += ["", "Veja em `/feedback` as perguntas mal respondidas: são candidatas a "
                  "novos documentos ou soluções na base."]
    return "\n".join(lines)


def today_report(now: datetime, history_dir: Path = HISTORY_DIR,
                 feedback_file: Path = FEEDBACK_FILE, reminders=None, monitors=None,
                 inbox: list | None = None) -> str:
    """Painel do dia (`/hoje`): atendimentos, lembretes, recebidos de colegas, monitores e avaliações.

    `inbox`: itens não lidos da caixa de entrada (`handoff.pending`); None = sem equipe configurada."""
    history_dir = conv_store.resolve(history_dir)
    day = f"{now:%Y-%m-%d}"
    conversations = sorted(history_dir.glob(f"{day}_*.md")) if history_dir.exists() else []
    questions = 0
    for path in conversations:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        questions += sum(1 for m in _USER_MSG.findall(text) if m.strip() and not m.strip().startswith("/"))
    feedback = [e for e in load_feedback(feedback_file) if str(e.get("quando", "")).startswith(day)]
    good = sum(e.get("avaliacao") == "positiva" for e in feedback)

    lines = [f"## Hoje, {now:%d/%m/%Y}", "",
             f"- **Atendimentos:** {len(conversations)} conversa(s), {questions} pergunta(s)",
             f"- **Tempo de atendimento:** {time_line(conversations)}",
             f"- **Avaliações:** 👍 {good} · 👎 {len(feedback) - good}" if feedback
             else "- **Avaliações:** nenhuma ainda"]

    pending = reminders.pending() if reminders is not None else []
    today_items = [r for r in pending if r.due.date() == now.date()]
    later = len(pending) - len(today_items)
    lines += ["", "**⏰ Lembretes de hoje**"]
    if today_items:
        lines += [f"- {r.due:%H:%M} — {r.text}" + (" *(atrasado)*" if r.due < now else "")
                  for r in today_items]
    else:
        lines.append("- nenhum")
    if later:
        lines.append(f"- *e mais {later} para os próximos dias (`/lembretes`)*")

    if inbox is not None:
        lines += ["", "**📨 Recebidos de colegas**"]
        if not inbox:
            lines.append("- nada novo")
        for n, item in enumerate(inbox[::-1][:5], 1):  # mais recentes primeiro, como no /recebidos
            start = " ".join(item.text.split())
            start = start if len(start) <= 70 else start[:70].rstrip() + "…"
            kind = "⏰ lembrete" if item.kind == "lembrete" else "📨 atendimento"
            lines.append(f"- {kind} de **{item.sender}** ({item.when}): {start}")
        if len(inbox) > 5:
            lines.append(f"- *e mais {len(inbox) - 5}*")
        if inbox:
            lines.append("- *Abra com `/recebidos <nº>`.*")

    items = monitors.load() if monitors is not None else []
    lines += ["", "**🔔 Monitores**"]
    if not items:
        lines.append("- nenhum ativo (`/monitorar <consulta> 5m`)")
    for m in items:
        if m.last_error:
            status = f"⚠ {m.last_error[:80]}"
        elif not m.last_run:
            status = "aguardando a primeira execução"
        else:
            status = f"🔴 {m.last_rows} linha(s)" if m.last_rows else "🟢 vazio"
        lines.append(f"- `{m.name}` (a cada {m.interval_min} min): {status}")
    return "\n".join(lines)


def _question_tokens(question: str) -> frozenset:
    from rag.retrieval import tokenize  # import tardio: report não depende da busca no import

    return frozenset(t for t in tokenize(question) if len(t) > 2)


def frequent_groups(history_dir: Path, now: datetime, days: int = 30,
                    top: int = 10) -> tuple[list[dict], int]:
    """([grupos de perguntas repetidas, mais frequentes primeiro], total analisado). Cada grupo tem
    'example', 'tokens', 'count' e 'variants' (as formas como perguntaram)."""
    history_dir = conv_store.resolve(history_dir)
    since = (now - timedelta(days=days)).strftime("%Y-%m-%d")
    files = sorted(history_dir.glob("*.md")) if history_dir.exists() else []
    questions: list[tuple[str, frozenset]] = []
    for path in files:
        if path.name[:10] < since:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for msg in _USER_MSG.findall(text):
            msg = " ".join(msg.split())
            if msg and not msg.startswith("/"):
                tokens = _question_tokens(msg)
                if tokens:
                    questions.append((msg, tokens))

    groups: list[dict] = []  # agrupamento guloso por similaridade (Jaccard)
    for msg, tokens in questions:
        for group in groups:
            inter = len(tokens & group["tokens"])
            if inter and inter / len(tokens | group["tokens"]) >= 0.5:
                group["count"] += 1  # compara sempre com a 1ª pergunta do grupo
                if msg not in group["variants"]:
                    group["variants"].append(msg)
                break
        else:
            groups.append({"example": msg, "tokens": tokens, "count": 1, "variants": [msg]})
    repeated = sorted((g for g in groups if g["count"] >= 2), key=lambda g: -g["count"])[:top]
    return repeated, len(questions)


def frequent_questions(history_dir: Path, now: datetime, days: int = 30,
                       feedback_file: Path = FEEDBACK_FILE, top: int = 10) -> str:
    """Agrupa perguntas parecidas dos últimos `days` dias (`/frequentes`)."""
    repeated, analyzed = frequent_groups(history_dir, now, days, top)
    if not repeated:
        return (f"Nenhuma pergunta repetida nos últimos {days} dias "
                f"({analyzed} pergunta(s) analisada(s) no histórico).")

    negatives = [_question_tokens(str(e.get("pergunta", ""))) for e in load_feedback(feedback_file)
                 if e.get("avaliacao") == "negativa"]
    lines = [f"**Perguntas mais frequentes — últimos {days} dias** "
             f"({analyzed} analisada(s)):", "",
             "| Nº | Vezes | Exemplo | 👎 |", "|---|---|---|---|"]
    for number, g in enumerate(repeated, 1):
        bad = any(n and len(n & g["tokens"]) / len(n | g["tokens"]) >= 0.5 for n in negatives)
        example = g["example"] if len(g["example"]) <= 100 else g["example"][:100] + "…"
        lines.append(f"| {number} | {g['count']} | {example.replace('|', '/')} | {'sim' if bad else ''} |")
    lines += ["", "Perguntas repetidas (principalmente as com 👎) são ótimas candidatas a um documento "
              "na base. Use `/frequentes criar <nº>` para montar o rascunho já com os exemplos."]
    return "\n".join(lines)
