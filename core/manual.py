"""Manual do usuário (`/manual` e "Manual do usuário" no menu da bandeja).

O manual é uma página HTML com as telas do SupAux, em `docs/manual/index.html`
(gerada/atualizada com `python scripts/gerar_manual.py`). Abre no navegador,
sem precisar de internet.
"""
from __future__ import annotations

from pathlib import Path

MANUAL_FILE = Path("docs/manual/index.html")


def manual_path() -> Path | None:
    return MANUAL_FILE.resolve() if MANUAL_FILE.is_file() else None


def command(arg: str = "") -> str:
    path = manual_path()
    if path is None:
        return ("Manual não encontrado em `docs/manual/index.html`. Baixe a versão mais recente "
                "do SupAux (o manual vem junto) ou veja a ajuda rápida com `/ajuda`.")
    return (f"📘 [Abrir o manual do usuário]({path.as_uri()}) — passo a passo com as telas do "
            "SupAux. Também fica no menu da bandeja → *Manual do usuário*.")
