"""Uso em equipe pela pasta compartilhada (Configurações → IA / RAG → Pasta da equipe).

Estrutura da pasta (ex.: `\\\\servidor\\SupAux`), tudo opcional:

    base\\                 documentos da base de conhecimento (equipe:)
    consultas\\  modelos\\  roteiros\\   glossario.txt  atalhos.txt
    notas\\<cliente>\\<analista>.md    notas de clientes (um arquivo por analista)
    auditoria\\<analista>_<computador>.jsonl   consultas executadas no banco
    versao.txt            versão publicada pela TI (aviso de atualização)

Cada analista grava só nos próprios arquivos: duas pessoas nunca escrevem no mesmo
arquivo ao mesmo tempo, o que evita conflito em pasta de rede.
"""
from __future__ import annotations

import getpass
import os
import re
import socket
import unicodedata
from pathlib import Path

VERSION_FILE = "versao.txt"


def _slug(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9._-]+", "_", ascii_text).strip("._-").lower()


def user_name() -> str:
    """Quem está usando: SUPAUX_USUARIO (se definido) ou o usuário do Windows."""
    raw = os.environ.get("SUPAUX_USUARIO", "").strip()
    if not raw:
        try:
            raw = getpass.getuser()
        except Exception:  # noqa: BLE001 - sem usuário no ambiente
            raw = ""
    return _slug(raw) or "analista"


def machine_name() -> str:
    try:
        return _slug(socket.gethostname()) or "computador"
    except OSError:
        return "computador"


def audit_file(team_dir: Path) -> Path:
    return Path(team_dir) / "auditoria" / f"{user_name()}_{machine_name()}.jsonl"


def _version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text)[:3])


def newer_version(team_dir: Path | None, current: str) -> str:
    """Aviso quando a TI publicou uma versão mais nova em `versao.txt` ('' se não houver).

    Formato do arquivo: 1ª linha a versão (ex.: 0.37.0); as demais, a mensagem para a
    equipe (onde baixar, o que muda…)."""
    if team_dir is None:
        return ""
    try:
        lines = (Path(team_dir) / VERSION_FILE).read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError):
        return ""
    if not lines or not _version_tuple(lines[0]):
        return ""
    published = lines[0].strip()
    if _version_tuple(published) <= _version_tuple(current):
        return ""
    message = "\n".join(line for line in lines[1:]).strip()
    return (f"🆕 **Versão {published} do SupAux disponível** (você usa a {current})."
            + (f"\n\n{message}" if message else
               " Peça a atualização ao responsável ou rode o instalador da pasta da equipe."))
