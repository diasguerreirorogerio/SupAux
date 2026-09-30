"""Sugestões de autocompletar do campo de mensagem.

Ao digitar `/`, sugere os comandos (com a descrição da ajuda); depois de
`/rodar `, `/modelo `, `/roteiro `, `/banco `, `/cliente `… sugere os nomes
disponíveis. O catálogo é montado pelo agente (na thread do worker) e a
interface só filtra, então digitar nunca espera disco ou rede.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

MAX_SUGGESTIONS = 8
MULTIWORD = {"/cliente", "/nota"}  # nomes de clientes podem ter espaços
SUFFIX = {"/nota": " | "}          # depois do cliente vem o texto da nota
_HELP_ROW = re.compile(r"^\| `(/[\w-]+)([^`]*)` \| (.+?) \|$")


@dataclass
class Suggestion:
    insert: str   # texto que substitui o campo
    label: str    # o que aparece na lista
    detail: str   # descrição curta


@dataclass
class Catalog:
    commands: list[tuple[str, str, str]] = field(default_factory=list)  # (cmd, uso, descrição)
    args: dict[str, list[tuple[str, str]]] = field(default_factory=dict)  # cmd -> [(nome, desc)]


def commands_from_help(help_text: str) -> list[tuple[str, str, str]]:
    """Extrai (comando, argumentos, descrição) da tabela de /ajuda."""
    found = []
    for line in help_text.splitlines():
        match = _HELP_ROW.match(line.strip())
        if match:
            usage = match.group(2).replace("\\|", "|").strip()
            desc = match.group(3).replace("\\|", "|").replace("`", "")
            found.append((match.group(1), usage, desc))
    return found


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def suggest(text: str, catalog: Catalog) -> list[Suggestion]:
    if not text.startswith("/") or "\n" in text:
        return []
    cmd, space, rest = text.partition(" ")
    if not space:  # ainda digitando o comando
        typed = cmd.lower()
        return [Suggestion(c + " ", f"{c} {usage}".strip(), desc)
                for c, usage, desc in catalog.commands if c.startswith(typed)
                and c != typed][:MAX_SUGGESTIONS]
    cmd = cmd.lower()
    names = catalog.args.get(cmd)
    if not names or (" " in rest.strip() and cmd not in MULTIWORD) or "|" in rest:
        return []  # argumento já escolhido
    typed = _fold(rest.strip())
    starts = [(n, d) for n, d in names if _fold(n).startswith(typed)]
    contains = [(n, d) for n, d in names if typed and typed in _fold(n) and (n, d) not in starts]
    return [Suggestion(f"{cmd} {n}{SUFFIX.get(cmd, ' ')}", n, d)
            for n, d in (starts + contains) if _fold(n) != typed][:MAX_SUGGESTIONS]
