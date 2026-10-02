"""Registro das consultas executadas no banco (`/consultas-executadas`).

Transparência: o analista vê exatamente o que rodou, inclusive o que a IA
consultou sozinha, quanto tempo levou e quantas linhas voltaram, e pode repetir
uma consulta. Fica só neste computador (`data/consultas_executadas.jsonl`),
guarda o SQL e os parâmetros (nunca os resultados) e mantém as últimas
`MAX_ENTRIES` execuções. Segue a opção "salvar histórico": desligada, nada é gravado.

Com a pasta da equipe configurada, cada consulta também vai para a auditoria central
(`<pasta da equipe>/auditoria/<analista>_<computador>.jsonl`), independentemente do
histórico pessoal: é o controle da empresa sobre o que foi consultado no banco.
`/consultas-executadas equipe` junta os arquivos de todos.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

LOG_FILE = Path("data/consultas_executadas.jsonl")
MAX_ENTRIES = 500
MAX_TEAM_ENTRIES = 5000
SHOWN = 15
SOURCES = {"ia": "IA", "sql": "/sql", "rodar": "/rodar"}


class QueryLog:
    def __init__(self, path: Path = LOG_FILE, enabled: bool = True,
                 team_file: Path | None = None, user: str = "", machine: str = ""):
        self.path = Path(path)
        self.enabled = enabled
        self.team_file = Path(team_file) if team_file else None
        self.user, self.machine = user, machine

    def record(self, *, source: str, sql: str, params: dict | None, profile: str,
               result=None, error: str | None = None, elapsed_ms: int = 0,
               now: datetime | None = None) -> None:
        entry = {
            "quando": (now or datetime.now()).strftime("%d/%m/%Y %H:%M:%S"),
            "origem": source, "banco": profile or "", "sql": " ".join(sql.split()),
            "parametros": {k: str(v) for k, v in (params or {}).items()},
            "linhas": len(result.rows) if result is not None else None,
            "truncado": bool(getattr(result, "truncated", False)),
            "ms": elapsed_ms, "erro": error or "",
        }
        if self.enabled:
            _append_bounded(self.path, entry, MAX_ENTRIES)
        if self.team_file is not None:
            _append_bounded(self.team_file,
                            dict(entry, usuario=self.user, maquina=self.machine),
                            MAX_TEAM_ENTRIES)

    def _lines(self) -> list[str]:
        return _read_lines(self.path)

    def entries(self) -> list[dict]:
        return _parse(self._lines())

    def team_entries(self) -> list[dict]:
        """Auditoria de toda a equipe, da mais antiga para a mais recente."""
        if self.team_file is None:
            return []
        try:
            files = sorted(self.team_file.parent.glob("*.jsonl"))
        except OSError:
            return []
        entries = [e for f in files for e in _parse(_read_lines(f))]
        return sorted(entries, key=lambda e: _when(e.get("quando", "")))


def _read_lines(path: Path) -> list[str]:
    try:
        return [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except OSError:
        return []


def _parse(lines: list[str]) -> list[dict]:
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue  # linha corrompida: ignora
    return out


def _append_bounded(path: Path, entry: dict, limit: int) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = _read_lines(path)
        lines.append(json.dumps(entry, ensure_ascii=False))
        path.write_text("\n".join(lines[-limit:]) + "\n", encoding="utf-8")
    except OSError:
        log.warning("Não foi possível gravar %s", path, exc_info=True)


def _when(text: str) -> datetime:
    try:
        return datetime.strptime(text, "%d/%m/%Y %H:%M:%S")
    except ValueError:
        return datetime.min


def _result_text(e: dict) -> str:
    if e.get("erro"):
        return "⚠ erro"
    rows = e.get("linhas")
    return "—" if rows is None else f"{rows}{'+' if e.get('truncado') else ''}"


def purge_file(path: Path, days: int, now: datetime | None = None) -> int:
    """Remove de um arquivo de auditoria as entradas com mais de `days` dias.

    Devolve quantas foram removidas. Cada analista só limpa o próprio arquivo."""
    if days <= 0:
        return 0
    limit = (now or datetime.now()) - timedelta(days=days)
    lines = _read_lines(path)
    kept = []
    for line in lines:
        try:
            old = _when(json.loads(line).get("quando", "")) < limit
        except (ValueError, AttributeError):
            old = False  # linha ilegível: não mexe
        if not old:
            kept.append(line)
    removed = len(lines) - len(kept)
    if removed:
        try:
            path.write_text(("\n".join(kept) + "\n") if kept else "", encoding="utf-8")
        except OSError:
            log.warning("Não foi possível limpar %s", path, exc_info=True)
            return 0
    return removed


def team_report(qlog: QueryLog, term: str = "") -> str:
    """`/consultas-executadas equipe [analista]`: auditoria central (pasta da equipe)."""
    if qlog.team_file is None:
        return ("A auditoria da equipe usa a pasta compartilhada, que não está configurada "
                "(Configurações → IA / RAG → Pasta da equipe).")
    entries = qlog.team_entries()[::-1]
    term = term.strip().lower()
    if term:
        entries = [e for e in entries if term in str(e.get("usuario", "")).lower()]
    if not entries:
        return "Nenhuma consulta na auditoria da equipe" + (f" de **{term}**." if term else ".")
    lines = [f"**Auditoria da equipe** — {len(entries)} consulta(s)"
             + (f" de **{term}**" if term else "") + ", mais recentes primeiro:", "",
             "| Quando | Analista | Origem | Banco | Linhas | Consulta |",
             "|---|---|---|---|---|---|"]
    for e in entries[:SHOWN * 2]:
        sql = e["sql"] if len(e["sql"]) <= 60 else e["sql"][:60].rstrip() + "…"
        lines.append(f"| {e['quando']} | {e.get('usuario') or '?'} | "
                     f"{SOURCES.get(e['origem'], e['origem'])} | {e.get('banco') or '—'} | "
                     f"{_result_text(e)} | `{sql.replace('|', '¦')}` |")
    if len(entries) > SHOWN * 2:
        lines.append(f"\n*Mostrando {SHOWN * 2} de {len(entries)}. Os arquivos completos "
                     f"ficam em `{qlog.team_file.parent}`.*")
    return "\n".join(lines)


def report(qlog: QueryLog, arg: str = "") -> str:
    """`/consultas-executadas [ia|sql|rodar|<nº>|equipe [analista]]`."""
    first, _, rest = arg.strip().partition(" ")
    if first.lower() == "equipe":
        return team_report(qlog, rest)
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
