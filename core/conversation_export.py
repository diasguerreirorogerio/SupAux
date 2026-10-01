"""Salva a conversa atual num arquivo legível (`/salvar-conversa`).

HTML (padrão): abre em qualquer navegador e pode ser anexado ao chamado ou
enviado ao cliente. Markdown: texto puro, bom para colar em wiki/chamado.
Os arquivos ficam em `data/exportacoes/`, no próprio computador, com o texto
completo (como `/exportar`: o arquivo não sai da máquina nem vai para a IA).
"""
from __future__ import annotations

import html
import re
from datetime import datetime
from pathlib import Path

from core.export import EXPORT_DIR
from core.summary import Entry, duration_text

FORMATS = ("html", "md")
COMMAND = "/salvar-conversa"

_FENCE = re.compile(r"^```")
_TABLE_SEP = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?$")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_ITALIC = re.compile(r"(?<![*\w])\*(?!\s)(.+?)(?<!\s)\*(?![*\w])")
_CODE = re.compile(r"`([^`]+)`")

_CSS = """
body{font-family:Segoe UI,Arial,sans-serif;max-width:900px;margin:24px auto;padding:0 16px;
color:#1f2328;background:#fff;line-height:1.45}
h1{font-size:1.4em;margin-bottom:4px}.meta{color:#656d76;margin-bottom:20px}
.msg{border-radius:8px;padding:10px 14px;margin:10px 0}
.user{background:#ddf4ff}.bot{background:#f6f8fa}
.who{font-size:.85em;color:#656d76;margin-bottom:4px}
pre{background:#eaeef2;padding:8px;border-radius:6px;overflow-x:auto;white-space:pre-wrap}
code{background:#eaeef2;padding:0 3px;border-radius:3px}
table{border-collapse:collapse;margin:6px 0}td,th{border:1px solid #d0d7de;padding:3px 8px}
th{background:#eaeef2}p{margin:4px 0}
"""


def relevant(entries: list[Entry]) -> list[Entry]:
    """Tira da exportação os próprios `/salvar-conversa` e suas respostas."""
    out: list[Entry] = []
    skip_reply = False
    for stamp, who, text in entries:
        if who == "Usuário" and text.strip().lower().startswith(COMMAND):
            skip_reply = True
            continue
        if skip_reply and who != "Usuário":
            skip_reply = False
            continue
        skip_reply = False
        out.append((stamp, who, text))
    return out


def save(entries: list[Entry], fmt: str = "html", now: datetime | None = None,
         directory: Path = EXPORT_DIR) -> Path:
    fmt = (fmt or "html").strip().lower().lstrip(".")
    if fmt not in FORMATS:
        raise ValueError(f"Formato `{fmt}` não suportado. Use `html` ou `md`.")
    now = now or datetime.now()
    directory.mkdir(parents=True, exist_ok=True)
    base = f"conversa_{now:%Y-%m-%d_%H%M%S}"
    path = directory / f"{base}.{fmt}"
    n = 2
    while path.exists():
        path = directory / f"{base}_{n}.{fmt}"
        n += 1
    body = to_html(entries, now) if fmt == "html" else to_markdown(entries, now)
    path.write_text(body, encoding="utf-8")
    return path


def _header(entries: list[Entry], now: datetime) -> str:
    duration = duration_text(entries)
    return f"Salva em {now:%d/%m/%Y %H:%M}" + (f" · Duração: {duration}" if duration else "")


def to_markdown(entries: list[Entry], now: datetime) -> str:
    lines = ["# Atendimento — SupAux", "", f"*{_header(entries, now)}*", ""]
    for stamp, who, text in entries:
        lines += [f"### {who} — {stamp}", "", text.strip(), ""]
    return "\n".join(lines)


def to_html(entries: list[Entry], now: datetime) -> str:
    parts = ["<!doctype html>", '<html lang="pt-BR"><head><meta charset="utf-8">',
             "<title>Atendimento — SupAux</title>", f"<style>{_CSS}</style></head><body>",
             "<h1>Atendimento — SupAux</h1>",
             f'<div class="meta">{html.escape(_header(entries, now))}</div>']
    for stamp, who, text in entries:
        css = "user" if who == "Usuário" else "bot"
        parts.append(f'<div class="msg {css}"><div class="who">{html.escape(who)} — '
                     f"{html.escape(stamp)}</div>{markdown_to_html(text)}</div>")
    parts.append("</body></html>")
    return "\n".join(parts)


def _inline(text: str) -> str:
    """Escapa o texto e aplica o Markdown de linha (código, negrito, itálico, links)."""
    codes: list[str] = []

    def keep_code(m: re.Match) -> str:
        codes.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00{len(codes) - 1}\x00"

    text = html.escape(_CODE.sub(keep_code, text), quote=False)
    text = _LINK.sub(_link, text)
    text = _BOLD.sub(r"<strong>\1</strong>", text)
    text = _ITALIC.sub(r"<em>\1</em>", text)
    return re.sub("\x00(\\d+)\x00", lambda m: codes[int(m.group(1))], text)


def _link(m: re.Match) -> str:
    """Só links seguros viram <a> (nada de `javascript:` vindo da conversa)."""
    url = m.group(2)
    if not re.match(r"(?i)^(https?|file|mailto):", url):
        return m.group(0)
    return f'<a href="{url.replace(chr(34), "&quot;")}">{m.group(1)}</a>'


def _cells(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith(r"\|"):
        line = line[:-1]
    return [c.strip().replace(r"\|", "|") for c in re.split(r"(?<!\\)\|", line)]


def markdown_to_html(text: str) -> str:
    """Markdown simples das respostas do SupAux: blocos de código, tabelas, títulos,
    listas e parágrafos. O resto vira texto escapado (nunca HTML cru da conversa)."""
    lines = text.strip().splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if _FENCE.match(line.strip()):
            block = []
            i += 1
            while i < len(lines) and not _FENCE.match(lines[i].strip()):
                block.append(lines[i])
                i += 1
            out.append("<pre><code>" + html.escape("\n".join(block)) + "</code></pre>")
            i += 1
            continue
        if (line.strip().startswith("|") and i + 1 < len(lines)
                and _TABLE_SEP.match(lines[i + 1].strip())):
            head = "".join(f"<th>{_inline(c)}</th>" for c in _cells(line))
            rows = []
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append("<tr>" + "".join(f"<td>{_inline(c)}</td>"
                                             for c in _cells(lines[i])) + "</tr>")
                i += 1
            out.append(f"<table><tr>{head}</tr>{''.join(rows)}</table>")
            continue
        heading = re.match(r"^(#{1,4})\s+(.*)", line)
        if heading:
            level = len(heading.group(1)) + 1  # h1 é o título da página
            out.append(f"<h{level}>{_inline(heading.group(2))}</h{level}>")
        elif re.match(r"^\s*([-*]|\d+\.)\s+", line):
            items = []
            while i < len(lines) and re.match(r"^\s*([-*]|\d+\.)\s+", lines[i]):
                items.append("<li>" + _inline(re.sub(r"^\s*([-*]|\d+\.)\s+", "", lines[i]))
                             + "</li>")
                i += 1
            out.append("<ul>" + "".join(items) + "</ul>")
            continue
        elif line.strip():
            out.append(f"<p>{_inline(line)}</p>")
        i += 1
    return "\n".join(out)
