"""Transforma o que deu certo no atendimento em conhecimento reaproveitável.

- `save_solution`: uma resposta do chat vira um artigo `.md` em
  `<base>/solucoes/` (clique direito na resposta → Salvar na base).
- `save_query`: o último `/sql` vira uma consulta salva em `data/consultas/`
  (`/salvar-consulta <nome> [descrição]`).
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from core.export import slugify
from tools import database_tools as db
from tools import saved_queries as saved

SOLUTIONS_SUBDIR = "solucoes"
_QUERY_NAME = re.compile(r"^[a-z0-9_]{2,40}$")


def save_solution(kb_dir: str | Path, title: str, question: str, answer: str,
                  now: datetime | None = None) -> Path:
    now = now or datetime.now()
    title = " ".join(title.split()) or "Solução"
    folder = Path(kb_dir) / SOLUTIONS_SUBDIR
    folder.mkdir(parents=True, exist_ok=True)
    base = f"{now:%Y-%m-%d}_{slugify(title)}"
    path = folder / f"{base}.md"
    n = 2
    while path.exists():
        path = folder / f"{base}_{n}.md"
        n += 1
    body = [f"# {title}", "", f"*Solução registrada pelo SupAux em {now:%d/%m/%Y %H:%M}.*", ""]
    if question.strip():
        body += ["## Problema", "", question.strip(), ""]
    body += ["## Solução", "", answer.strip(), ""]
    path.write_text("\n".join(body), encoding="utf-8")
    return path


def save_frequent_draft(kb_dir: str | Path, example: str, variants: list[str], count: int,
                        title: str = "", now: datetime | None = None) -> Path:
    """Rascunho de documento a partir de uma pergunta frequente (`/frequentes criar`).

    Vai para `<base>/solucoes/` já indexável; o topo pede para completar a solução antes de usar."""
    now = now or datetime.now()
    title = " ".join(title.split()) or example[:80]
    folder = Path(kb_dir) / SOLUTIONS_SUBDIR
    folder.mkdir(parents=True, exist_ok=True)
    base = f"{now:%Y-%m-%d}_{slugify(title) or 'frequente'}"
    path, n = folder / f"{base}.md", 2
    while path.exists():
        path = folder / f"{base}_{n}.md"
        n += 1
    body = [f"# {title}", "",
            f"*Rascunho criado pelo SupAux em {now:%d/%m/%Y %H:%M}: perguntada {count} vezes nos atendimentos.*", "",
            "> **Antes de usar:** escreva a solução abaixo e apague este aviso.", "", "## Problema", "", example, ""]
    others = [v for v in variants if v != example][:8]
    if others:
        body += ["Como as pessoas perguntaram:", ""] + [f"- {v[:200]}" for v in others] + [""]
    body += ["## Solução", "", "*(escreva aqui o passo a passo correto)*", ""]
    path.write_text("\n".join(body), encoding="utf-8")
    return path


def save_query(sql: str, arg: str, directory: Path = saved.QUERIES_DIR) -> str:
    """Trata `/salvar-consulta <nome> [descrição]` e devolve a resposta para o chat."""
    usage = ("Uso: `/salvar-consulta <nome> [descrição]` logo depois de um `/sql` que "
             "funcionou. Ex.: `/salvar-consulta pedidos_travados Pedidos parados há 1 dia`")
    name, _, description = arg.strip().partition(" ")
    if not name:
        return usage
    name = name.lower()
    if not _QUERY_NAME.match(name):
        return (f"⚠ Nome inválido: `{name}`. Use de 2 a 40 letras minúsculas, números "
                "ou `_` (ex.: `pedidos_travados`).")
    if not sql:
        return "Nenhum `/sql` executado com sucesso nesta conversa ainda. " + usage
    try:
        db.validate_select(sql)
    except db.QueryRejected as exc:  # não deveria acontecer: só guardamos SQL que rodou
        return f"⛔ Consulta não pode ser salva: {exc}"
    path = directory / f"{name}.sql"
    if path.exists():
        return (f"⚠ Já existe a consulta `{name}`. Escolha outro nome ou apague "
                f"`{path}` antes.")
    description = " ".join(description.split()) or name.replace("_", " ").capitalize()
    directory.mkdir(parents=True, exist_ok=True)
    text = sql.strip().rstrip(";")
    path.write_text(f"-- {description}\n{text}\n", encoding="utf-8")
    return (f"💾 Consulta salva como `{name}`: rode com `/rodar {name}`.\n\n"
            f"*Para pedir valores na hora, edite o arquivo e troque o valor fixo por "
            f"`:parametro` (ex.: `WHERE login = :login`).* "
            f"[Abrir arquivo]({path.resolve().as_uri()})")
