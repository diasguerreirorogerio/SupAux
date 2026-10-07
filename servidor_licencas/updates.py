"""Publicação de versões novas do SupAux (atualização automática dos clientes).

`python -m servidor_licencas publicar <SupAux-X.Y.Z-windows.zip> [--notas "..."]` copia o .zip
para a pasta de atualizações e grava `ultima.json`: versão, arquivo, SHA-256 e tamanho, ASSINADOS
com a chave privada das licenças. O SupAux confere essa assinatura com a chave pública embutida e,
depois do download, o SHA-256 — então nem um servidor invadido, nem alguém no meio do caminho,
consegue fazer os clientes instalarem outro arquivo sem a chave privada.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

from core import license as licensing

MANIFEST = "ultima.json"
NAME = re.compile(r"^SupAux-(\d+\.\d+\.\d+)-windows\.zip$")


class PublishError(RuntimeError):
    pass


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in text.split("."))


def current(folder: Path) -> dict | None:
    try:
        return json.loads((Path(folder) / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def publish(zip_path: Path, folder: Path, private_key: str, notes: str = "",
            now: datetime | None = None, force: bool = False) -> dict:
    zip_path, folder = Path(zip_path), Path(folder)
    match = NAME.match(zip_path.name)
    if not match:
        raise PublishError("use o .zip gerado pelo build, com o nome SupAux-X.Y.Z-windows.zip")
    if not zip_path.is_file():
        raise PublishError(f"arquivo não encontrado: {zip_path}")
    version = match[1]
    previous = current(folder)
    if previous and not force:
        old = previous.get("dados", {}).get("versao", "0.0.0")
        if _version(version) <= _version(old):
            raise PublishError(f"a versão publicada já é {old}; publique uma mais nova "
                               "(ou use --forcar para voltar a uma anterior)")
    folder.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with open(zip_path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    target = folder / zip_path.name
    if target.resolve() != zip_path.resolve():
        shutil.copy2(zip_path, target)
    manifest = licensing.sign({
        "tipo": "atualizacao", "versao": version, "arquivo": zip_path.name,
        "sha256": digest.hexdigest(), "tamanho": target.stat().st_size, "notas": notes.strip(),
        "publicada": (now or datetime.now()).isoformat(timespec="seconds"),
    }, private_key)
    tmp = folder / (MANIFEST + ".tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(folder / MANIFEST)  # troca atômica: ninguém lê um manifesto pela metade
    return manifest
