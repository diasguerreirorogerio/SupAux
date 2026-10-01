"""Registro das consultas executadas no banco (`/consultas-executadas`).

Transparência: o analista vê exatamente o que rodou, inclusive o que a IA
consultou sozinha, quanto tempo levou e quantas linhas voltaram, e pode repetir
uma consulta. Fica só neste computador (`data/consultas_executadas.jsonl`),
guarda o SQL e os parâmetros (nunca os resultados) e mantém as últimas
`MAX_ENTRIES` execuções. Segue a opção "salvar histórico": desligada, nada é gravado.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

LOG_FILE = Path("data/consultas_executadas.jsonl")
MAX_ENTRIES = 500
SHOWN = 15
SOURCES = {"ia": "IA", "sql": "/sql", "rodar": "/rodar"}


class QueryLog:
    def __init__(self, path: Path = LOG_FILE, enabled: bool = True):
        self.path = Path(path)
        self.enabled = enabled

    def record(self, *, source: str, sql: str, params: dict | None, profile: str,
               result=None, error: str | None = None, elapsed_ms: int = 0,
               now: datetime | None = None) -> None:
        if not self.enabled:
            return
        entry = {
            "quando": (now or datetime.now()).strftime("%d/%m/%Y %H:%M:%S"),
            "origem": source, "banco": profile or "", "sql": " ".join(sql.split()),
            "parametros": {k: str(v) for k, v in (params or {}).items()},
            "linhas": len(result.rows) if result is not None else None,
            "truncado": bool(getattr(result, "truncated", False)),
            "ms": elapsed_ms, "erro": error or "",
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            lines = self._lines()
            lines.append(json.dumps(entry, ensure_ascii=False))
            self.path.write_text("\n".join(lines[-MAX_ENTRIES:]) + "\n", encoding="utf-8")
        except OSError:
            log.warning("Não foi possível gravar %s", self.path, exc_info=True)

    def _lines(self) -> list[str]:
        try:
            return [line for line in self.path.read_text(encoding="utf-8").splitlines()
                    if line.strip()]
        except OSError:
            return []

    def entries(self) -> list[dict]:
        out = []
        for line in self._lines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue  # linha corrompida: ignora
        return out


def _result_text(e: dict) -> str:
    if e.get("erro"):
        return "⚠ erro"
    rows = e.get("linhas")
    return "—" if rows is None else f"{rows}{'+' if e.get('truncado') else ''}"


def report(qlog: QueryLog, arg: str = "") -> str:
    """`/consultas-executadas [ia|sql|rodar|<nº>]`."""
    if not qlog.enabled:
        return ("O registro de consultas segue a opção *salvar histórico*, que está desligada "
                "(Configurações → Geral).")
    entries = qlog.entries()[::-1]  # mais recente primeiro
    if not entries:
        return "Nenhuma consulta executada ainda (registro em `data/consultas_executadas.jsonl`)."
    arg = arg.strip().lower()
    if arg.isdigit():
        n = int(arg)
        if not 1 <= n <= len(entries):
            return f"Não há a consulta nº {n}. Veja a lista com `/consultas-executadas`."
        e = entries[n - 1]
        lines = [f"**Consulta nº {n}** — {e['quando']}, {SOURCES.get(e['origem'], e['origem'])}"
                 + (f", banco {e['banco']}" if e.get("banco") else ""), "",
                 "```sql", e["sql"], "```"]
        if e.get("parametros"):
            lines.append("Parâmetros: " + ", ".join(f"`{k}` = {v}"
                                                     for k, v in e["parametros"].items()))
        lines.append(f"Resultado: {_result_text(e)} linha(s) em {e.get('ms', 0)} ms"
                     if not e.get("erro") else f"Erro: {e['erro']}")
        if not e.get("parametros"):
            lines += ["", f"Para rodar de novo: `/sql {e['sql']}`"]
        return "\n".join(lines)
    if arg and arg not in SOURCES:
        return "Uso: `/consultas-executadas [ia|sql|rodar|nº]`."
    numbered = [(i, e) for i, e in enumerate(entries, 1) if not arg or e["origem"] == arg]
    if not numbered:
        return f"Nenhuma consulta de origem **{SOURCES[arg]}** no registro."
    title = f"**Últimas consultas executadas{' pela ' + SOURCES[arg] if arg == 'ia' else ''}**"
    lines = [title + " — `/consultas-executadas <nº>` mostra o SQL completo:", "",
             "| Nº | Quando | Origem | Banco | Linhas | Tempo | Consulta |",
             "|---|---|---|---|---|---|---|"]
    for i, e in numbered[:SHOWN]:
        sql = e["sql"] if len(e["sql"]) <= 60 else e["sql"][:60].rstrip() + "…"
        lines.append(f"| {i} | {e['quando']} | {SOURCES.get(e['origem'], e['origem'])} | "
                     f"{e.get('banco') or '—'} | {_result_text(e)} | {e.get('ms', 0)} ms | "
                     f"`{sql.replace('|', '¦')}` |")
    if len(numbered) > SHOWN:
        lines.append(f"\n*Mostrando {SHOWN} de {len(numbered)}.*")
    return "\n".join(lines)
