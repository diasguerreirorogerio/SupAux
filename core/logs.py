"""Análise de arquivos de log (`/log <arquivo>` ou arrastar um .log no chat).

Lê só o final do arquivo (logs podem ter gigabytes), separa as linhas de erro,
agrupa as repetidas (ignorando datas, horas e números variáveis) e monta um
resumo curto: é isso que vai para a IA, nunca o arquivo inteiro.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

MAX_BYTES = 256 * 1024      # lê no máximo os últimos 256 KB
MAX_GROUPS = 15
TAIL_LINES = 30
MAX_LINE = 300

ERROR_PATTERN = re.compile(
    r"\b(error|erro|exception|exce[cç][aã]o|fatal|falha|failed|failure|critical|cr[ií]tico|"
    r"traceback|panic|denied|negado|timeout|timed out|refused|recusad[ao]|"
    r"ORA-\d+|SQLSTATE|PLS-\d+|HTTP\s?5\d\d)\b",
    re.IGNORECASE)
WARNING_PATTERN = re.compile(r"\b(warn|warning|aviso|alerta)\b", re.IGNORECASE)
_VOLATILE = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?|\d{2}/\d{2}/\d{4}(?: \d{2}:\d{2}(?::\d{2})?)?"
    r"|\b\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\b|0x[0-9a-f]+|\b[0-9a-f]{8}-[0-9a-f-]{27}\b|\d+",
    re.IGNORECASE)
_CODE = re.compile(r"\b(?:ORA-\d{5}|PLS-\d{5}|SQLSTATE\s*\w{5}|E-?\d{3,}|erro\s+\d{3,}|error\s+\d{3,})\b",
                   re.IGNORECASE)


@dataclass
class LogSummary:
    name: str
    size: int
    lines: int
    partial: bool
    errors: list[tuple[str, int]] = field(default_factory=list)   # (linha exemplo, vezes)
    warnings: int = 0
    tail: list[str] = field(default_factory=list)
    codes: list[str] = field(default_factory=list)

    def to_markdown(self) -> str:
        where = " (últimos 256 KB)" if self.partial else ""
        head = (f"**Log `{self.name}`** — {self.size / 1024:.0f} KB, {self.lines} linha(s) "
                f"analisada(s){where}. Erros distintos: **{len(self.errors)}**, "
                f"avisos: {self.warnings}.")
        parts = [head]
        if self.errors:
            parts += ["", "| Vezes | Erro (última ocorrência) |", "|---|---|"]
            parts += [f"| {n} | `{line.replace('|', '/').replace('`', chr(39))}` |"
                      for line, n in self.errors]
        if self.codes:
            parts += ["", "Códigos encontrados: " + ", ".join(f"`{c}`" for c in self.codes)]
        return "\n".join(parts)

    def for_llm(self) -> str:
        """Resumo + final do log, em texto puro, para a IA diagnosticar."""
        errors = "\n".join(f"[{n}x] {line}" for line, n in self.errors) or "(nenhuma)"
        tail = "\n".join(self.tail)
        return (f"Arquivo: {self.name} ({self.lines} linhas analisadas)\n\n"
                f"LINHAS DE ERRO (agrupadas, com repetições):\n{errors}\n\n"
                f"ÚLTIMAS LINHAS DO LOG:\n{tail}")


def _group_key(line: str) -> str:
    """Linha sem datas, horas e números variáveis — mas com os códigos de erro intactos,
    para que 'tentativa 1' e 'tentativa 2' se agrupem e ORA-12541 não vire ORA-#."""
    codes: list[str] = []

    def keep(match: re.Match) -> str:  # marcador sem dígitos: sobrevive à troca por "#"
        codes.append(match.group(0).lower())
        return "\x00" + chr(ord("a") + len(codes) - 1) + "\x00" if len(codes) <= 26 else "#"

    text = _VOLATILE.sub("#", _CODE.sub(keep, line.lower()))
    return re.sub("\x00([a-z])\x00", lambda m: codes[ord(m.group(1)) - ord("a")], text)


def _read_tail(path: Path) -> tuple[str, bool]:
    size = path.stat().st_size
    with path.open("rb") as fh:
        if size > MAX_BYTES:
            fh.seek(size - MAX_BYTES)
        raw = fh.read()
    partial = size > MAX_BYTES
    if partial:  # descarta a primeira linha, provavelmente cortada no meio
        raw = raw.split(b"\n", 1)[-1]
    for encoding in ("utf-8", "cp1252"):
        try:
            return raw.decode(encoding), partial
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace"), partial


def analyze_log(path: Path) -> LogSummary:
    text, partial = _read_tail(path)
    lines = [line.rstrip() for line in text.splitlines()]
    groups: dict[str, list] = {}  # chave normalizada -> [última linha, vezes, ordem]
    warnings = 0
    codes: dict[str, None] = {}
    for n, line in enumerate(lines):
        if not line.strip():
            continue
        if ERROR_PATTERN.search(line):
            short = line.strip()[:MAX_LINE]
            key = _group_key(short)
            entry = groups.setdefault(key, [short, 0, n])
            entry[0], entry[1], entry[2] = short, entry[1] + 1, n
            for code in _CODE.findall(line):
                codes.setdefault(" ".join(code.upper().split()), None)
        elif WARNING_PATTERN.search(line):
            warnings += 1
    ranked = sorted(groups.values(), key=lambda e: (-e[1], -e[2]))[:MAX_GROUPS]
    tail = [line[:MAX_LINE] for line in lines if line.strip()][-TAIL_LINES:]
    return LogSummary(path.name, path.stat().st_size, len(lines), partial,
                      [(e[0], e[1]) for e in ranked], warnings, tail, list(codes)[:10])


def parse_path(arg: str) -> Path | None:
    arg = arg.strip().strip('"').strip("'")
    return Path(arg).expanduser() if arg else None
