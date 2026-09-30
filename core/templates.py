"""Modelos de resposta ao cliente (`data/modelos/*.md`).

Cada arquivo é um texto pronto; a primeira linha `# Título` (opcional) vira a
descrição. Campos entre chaves são preenchidos no uso:
    /modelo chamado_resolvido cliente=Maria protocolo=12345
`{data}` e `{hora}` são preenchidos automaticamente; campos não informados
continuam visíveis como `{campo}` para completar antes de enviar.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

TEMPLATES_DIR = Path("data/modelos")
_FIELD = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
AUTOMATIC = ("data", "hora")


@dataclass
class Template:
    name: str
    title: str
    body: str
    origin: str = "local"  # "local" ou "equipe" (pasta compartilhada)

    @property
    def fields(self) -> list[str]:
        return [f for f in dict.fromkeys(_FIELD.findall(self.body)) if f not in AUTOMATIC]


def load_templates(directory: Path = TEMPLATES_DIR,
                   team_dir: Path | None = None) -> dict[str, Template]:
    """Modelos da equipe (pasta compartilhada) + locais; mesmo nome: vale o local."""
    templates: dict[str, Template] = {}
    if team_dir is not None:
        templates.update(_load_dir(team_dir, "equipe"))
    templates.update(_load_dir(directory, "local"))
    return dict(sorted(templates.items()))


def _load_dir(directory: Path, origin: str) -> dict[str, Template]:
    templates: dict[str, Template] = {}
    try:
        paths = sorted(directory.glob("*.md")) if directory.exists() else []
    except OSError:  # pasta de rede indisponível
        return templates
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8-sig").strip()
        except OSError:
            continue
        title = ""
        first, _, rest = text.partition("\n")
        if first.startswith("# "):
            title, text = first[2:].strip(), rest.strip()
        templates[path.stem] = Template(path.stem, title, text, origin)
    return templates


def render(template: Template, values: dict[str, str], now: datetime | None = None) -> str:
    now = now or datetime.now()
    filled = {"data": now.strftime("%d/%m/%Y"), "hora": now.strftime("%H:%M"), **values}
    return _FIELD.sub(lambda m: filled.get(m.group(1), m.group(0)), template.body)


def catalog(templates: dict[str, Template]) -> str:
    if not templates:
        return (f"Nenhum modelo de resposta. Crie arquivos `.md` em `{TEMPLATES_DIR}` "
                "(primeira linha `# Título`; campos como `{cliente}`).")
    lines = ["| Modelo | Descrição | Campos |", "|---|---|---|"]
    for t in templates.values():
        fields = ", ".join(f"`{f}`" for f in t.fields) or "—"
        team = " 👥" if t.origin == "equipe" else ""
        lines.append(f"| `{t.name}`{team} | {t.title or '—'} | {fields} |")
    note = "\n\n👥 = compartilhado pela equipe" if any(
        t.origin == "equipe" for t in templates.values()) else ""
    return ("\n".join(lines) + note
            + "\n\nUse: `/modelo <nome> campo=valor …` (clique direito → Copiar mensagem).")
