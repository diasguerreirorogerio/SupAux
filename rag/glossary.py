"""Glossário de sinônimos da equipe, usado para ampliar a busca na base.

Arquivo `data/glossario.txt` (e, se houver, `<pasta da equipe>/glossario.txt`),
uma linha por grupo de termos equivalentes separados por `=`:

    nf = nota fiscal = nfe
    bd = banco de dados = database

Buscar "erro na NF" passa a encontrar também documentos que só falam em
"nota fiscal". Linhas começando com `#` são comentários. O arquivo é relido
sozinho quando muda.
"""
from __future__ import annotations

import logging
from pathlib import Path

log = logging.getLogger(__name__)

GLOSSARY_FILE = Path("data/glossario.txt")
EXAMPLE = """\
# Glossário do SupAux: termos equivalentes separados por "=" (um grupo por linha).
# A busca na base usa estes sinônimos: pesquisar "NF" também encontra "nota fiscal".
# Linhas com # são comentários. Edite à vontade; vale na próxima busca.
nf = nota fiscal = nfe
bd = banco de dados = database
cert = certificado digital = certificado
usuario = login = conta de acesso
senha = password
"""


class Glossary:
    def __init__(self, paths: list[Path]) -> None:
        self.paths = paths
        self._stamp: tuple = ()
        self.groups: list[list[list[str]]] = []  # grupo -> termos -> tokens

    def _current_stamp(self) -> tuple:
        stamp = []
        for path in self.paths:
            try:
                st = path.stat()
                stamp.append((str(path), st.st_mtime_ns, st.st_size))
            except OSError:
                stamp.append((str(path), None, None))
        return tuple(stamp)

    def refresh(self) -> None:
        stamp = self._current_stamp()
        if stamp == self._stamp:
            return
        self._stamp = stamp
        self.groups = []
        for path in self.paths:
            try:
                lines = path.read_text(encoding="utf-8-sig").splitlines()
            except OSError:
                continue
            for line in lines:
                group = parse_line(line)
                if group:
                    self.groups.append(group)

    def expand(self, tokens: list[str]) -> list[str]:
        """Acrescenta os tokens dos sinônimos dos termos presentes na consulta."""
        self.refresh()
        if not self.groups:
            return tokens
        present = set(tokens)
        extra: list[str] = []
        for group in self.groups:
            if any(term and set(term) <= present for term in group):
                for term in group:
                    extra += [t for t in term if t not in present and t not in extra]
        return tokens + extra


def parse_line(line: str) -> list[list[str]]:
    from rag.retrieval import tokenize  # evita import circular

    line = line.strip()
    if not line or line.startswith("#") or "=" not in line:
        return []
    terms = [tokenize(part) for part in line.split("=")]
    terms = [t for t in terms if t]
    return terms if len(terms) >= 2 else []


def ensure_example(path: Path = GLOSSARY_FILE) -> None:
    """Cria o glossário com exemplos na primeira vez (nunca sobrescreve)."""
    if path.exists():
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(EXAMPLE, encoding="utf-8")
    except OSError as exc:
        log.warning("Não foi possível criar o glossário (%s): %s", path, exc)


def add_group(text: str, path: Path = GLOSSARY_FILE) -> str:
    """`/sinonimo nf = nota fiscal` -> acrescenta a linha ao glossário local."""
    group = parse_line(text)
    if not group:
        return ("Uso: `/sinonimo termo = equivalente [= outro]`. "
                "Ex.: `/sinonimo nf = nota fiscal = nfe`")
    ensure_example(path)
    line = " = ".join(part.strip() for part in text.split("=") if part.strip())
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    return f"📖 Sinônimos adicionados: **{line}**. Já valem na próxima busca."


def catalog(glossary: Glossary) -> str:
    glossary.refresh()
    where = " e ".join(f"`{p}`" for p in glossary.paths)
    if not glossary.groups:
        return f"Glossário vazio. Adicione com `/sinonimo nf = nota fiscal` ou edite {where}."
    lines = [f"**Glossário** ({len(glossary.groups)} grupo(s)) — busca também pelos equivalentes:", ""]
    lines += ["- " + " = ".join(" ".join(t) for t in group) for group in glossary.groups[:60]]
    lines += ["", f"Edite em {where} ou adicione com `/sinonimo termo = equivalente`."]
    return "\n".join(lines)
