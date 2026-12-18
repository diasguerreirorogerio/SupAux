"""Pesquisa de satisfação do cliente (`/encerrar` e `/satisfacao`).

O `/encerrar` monta um texto curto para o analista mandar ao cliente pedindo uma nota de 1 a 5
(com o link do formulário da empresa, se houver um em Configurações → Geral). Quando o cliente
responde, `/satisfacao <nota> [comentário]` registra a nota no atendimento encerrado.

As notas ficam no banco do SupAux (tabela `satisfacao`) ou, sem ele, em `data/satisfacao.jsonl`.
O `/relatorio` mostra a média do período; o painel da equipe mostra só a média e a quantidade de
cada analista (nunca os comentários nem o conteúdo das conversas).

O link aceita os marcadores {analista}, {cliente} e {atendimento} (já codificados para URL).
"""
from __future__ import annotations

import json
import logging
import urllib.parse
from datetime import datetime
from pathlib import Path

from core import appdb, storage

log = logging.getLogger(__name__)

SATISFACTION_FILE = Path("data/satisfacao.jsonl")
MAX_COMMENT = 1000
SCALE = (1, 2, 3, 4, 5)
LOW_AVERAGE = 3.5  # abaixo disso (com respostas suficientes) vira destaque no /relatorio
MIN_ANSWERS = 3


def survey_text(link_template: str = "", analyst: str = "", client: str = "", attendance: str = "") -> str:
    """Texto para o cliente (pronto para copiar)."""
    text = ("Olá! Seu atendimento foi encerrado. De 1 a 5, que nota você dá para o atendimento? "
            "(1 = muito ruim, 5 = ótimo). Se quiser, conte em uma frase o que podemos melhorar.")
    link = fill_link(link_template, analyst, client, attendance)
    if link:
        text += f" Se preferir, responda aqui: {link}"
    return text


def fill_link(template: str, analyst: str = "", client: str = "", attendance: str = "") -> str:
    template = (template or "").strip()
    if not template.lower().startswith(("http://", "https://")):
        return ""
    for key, value in (("analista", analyst), ("cliente", client), ("atendimento", attendance)):
        template = template.replace("{" + key + "}", urllib.parse.quote(value or "", safe=""))
    return template


def parse(arg: str) -> tuple[int, str] | None:
    """'5 muito rápido' -> (5, 'muito rápido'); None se não começar com uma nota de 1 a 5."""
    first, _, rest = arg.strip().partition(" ")
    first = first.strip().rstrip(",.").removesuffix("/5")  # aceita "4/5"
    if not first.isdigit() or int(first) not in SCALE:
        return None
    return int(first), " ".join(rest.split())[:MAX_COMMENT]


def record(score: int, comment: str = "", conversation: str = "", client: str = "",
           path: Path | None = None, db=None, now: datetime | None = None) -> bool:
    if score not in SCALE:
        raise ValueError("a nota vai de 1 a 5")
    entry = {"quando": (now or datetime.now()).isoformat(timespec="seconds"), "nota": score,
             "comentario": comment[:MAX_COMMENT], "conversa": conversation, "cliente": client}
    db = db or appdb.backend(path, SATISFACTION_FILE)
    if db is not None:
        try:
            db.execute("INSERT INTO satisfacao (analista, maquina, quando, nota, comentario, conversa, cliente) "
                       "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                       (db.analyst, db.machine, entry["quando"], score, entry["comentario"],
                        conversation, client))
            return True
        except appdb.AppDbError as exc:
            log.warning("Nota de satisfação gravada em arquivo (banco indisponível): %s", exc)
    path = path or SATISFACTION_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as exc:
        log.warning("Não foi possível registrar a nota de satisfação: %s", exc)
        return False
    return True


def load(path: Path | None = None, db=None) -> list[dict]:
    """Notas deste analista (banco + arquivo), da mais antiga para a mais recente."""
    db = db or appdb.backend(path, SATISFACTION_FILE)
    entries: list[dict] = []
    if db is not None:
        try:
            rows = db.query("SELECT quando, nota, comentario, conversa, cliente FROM satisfacao "
                            "WHERE analista = %s ORDER BY quando, id", (db.analyst,))
            entries = [{"quando": r["quando"].isoformat(timespec="seconds"), "nota": int(r["nota"]),
                        "comentario": r["comentario"], "conversa": r["conversa"], "cliente": r["cliente"]}
                       for r in rows]
        except appdb.AppDbError as exc:
            log.warning("Notas de satisfação do banco indisponíveis: %s", exc)
    return entries + _load_file(path or SATISFACTION_FILE)


def _load_file(path: Path) -> list[dict]:
    out = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue  # linha corrompida não impede o relatório
        if isinstance(entry, dict) and entry.get("nota") in SCALE:
            out.append(entry)
    return out


@storage.importer("notas de satisfação")
def import_file(db, data_dir: Path) -> int:
    path = data_dir / SATISFACTION_FILE.name
    if not storage.begin(db, path):
        return 0
    entries = _load_file(path)
    with db.transaction() as tx:
        for e in entries:
            tx.execute("INSERT INTO satisfacao (analista, maquina, quando, nota, comentario, conversa, cliente) "
                       "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                       (db.analyst, db.machine, e.get("quando") or datetime.now().isoformat(timespec="seconds"),
                        int(e["nota"]), str(e.get("comentario", ""))[:MAX_COMMENT],
                        str(e.get("conversa", "")), str(e.get("cliente", ""))))
    storage.finish(db, path)
    return len(entries)


def in_period(entries: list[dict], prefix: str | None = None, days: set[str] | None = None) -> list[dict]:
    """Filtra por mês ('2026-12') ou por um conjunto de dias ('2026-12-01', ...)."""
    if days is not None:
        return [e for e in entries if str(e.get("quando", ""))[:10] in days]
    return [e for e in entries if str(e.get("quando", "")).startswith(prefix or "")]


def average(entries: list[dict]) -> float | None:
    scores = [int(e["nota"]) for e in entries if e.get("nota") in SCALE]
    return sum(scores) / len(scores) if scores else None


def fmt_average(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def summary(entries: list[dict]) -> str:
    """'4,6 de 5 (12 respostas)' ou '' sem respostas."""
    avg = average(entries)
    if avg is None:
        return ""
    n = len(entries)
    return f"{fmt_average(avg)} de 5 ({n} resposta{'s' if n != 1 else ''})"


def highlight(entries: list[dict]) -> str:
    """Frase para o bloco Destaques quando a média cai abaixo do limite ('' se não)."""
    avg = average(entries)
    if avg is None or len(entries) < MIN_ANSWERS or avg >= LOW_AVERAGE:
        return ""
    return (f"😟 A nota média dos clientes ficou em {fmt_average(avg)} de 5 ({len(entries)} respostas): "
            "veja os comentários em `/satisfacao`.")


def report(entries: list[dict], last: int = 8) -> str:
    """`/satisfacao` sem nota: média e as últimas respostas (as suas)."""
    if not entries:
        return ("Nenhuma nota de satisfação registrada ainda. O `/encerrar` monta o texto para o cliente; "
                "quando ele responder, registre com `/satisfacao <1 a 5> [comentário]`.")
    month = datetime.now().strftime("%Y-%m")
    this_month = in_period(entries, month)
    lines = [f"⭐ **Satisfação dos seus clientes:** {summary(entries)} no total"
             + (f"; {summary(this_month)} neste mês." if this_month else ".")]
    counts = {s: sum(int(e["nota"]) == s for e in entries) for s in SCALE}
    lines.append("Notas: " + " · ".join(f"{s}★ {counts[s]}" for s in reversed(SCALE)))
    lines += ["", "| Quando | Nota | Cliente | Comentário |", "|---|---|---|---|"]
    for e in reversed(entries[-last:]):
        comment = " ".join(str(e.get("comentario", "")).split())[:120].replace("|", "\\|") or "—"
        client = str(e.get("cliente") or "—").replace("|", "\\|")
        lines.append(f"| {str(e.get('quando', ''))[:16].replace('T', ' ')} | {e['nota']} | {client} | {comment} |")
    return "\n".join(lines)


def team_averages(db, since: datetime) -> dict[str, tuple[float, int]]:
    """Por analista: (média, quantidade) no período. Só números (LGPD): nada de comentários."""
    if db is None:
        return {}
    try:
        rows = db.query("SELECT analista, avg(nota)::float AS media, count(*) AS n FROM satisfacao "
                        "WHERE quando >= %s GROUP BY analista", (since,))
    except appdb.AppDbError:
        return {}
    return {r["analista"]: (float(r["media"]), int(r["n"])) for r in rows}
