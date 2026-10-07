"""Gravações de tela do atendimento (`data/gravacoes/`): nomes, descrição e retenção.

A gravação em si é feita pela interface (gui/screen_recorder.py). Aqui fica o que não depende
do Qt, para valer também nos testes e na limpeza ao abrir o SupAux.
"""
from __future__ import annotations

import re
import struct
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

RECORDINGS_DIR = Path("data/gravacoes")
SUFFIX = ".mp4"


def new_path(folder: Path = RECORDINGS_DIR, now: datetime | None = None) -> Path:
    """`AAAA-MM-DD_HHMMSS.mp4`, sem sobrescrever duas gravações no mesmo segundo."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    base = f"{(now or datetime.now()):%Y-%m-%d_%H%M%S}"
    path, n = folder / f"{base}{SUFFIX}", 2
    while path.exists():
        path = folder / f"{base}_{n}{SUFFIX}"
        n += 1
    return path


def describe_size(size_bytes: int) -> str:
    if size_bytes >= 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB".replace(".", ",")
    return f"{max(1, round(size_bytes / 1024))} KB"


def describe_duration(seconds: float) -> str:
    minutes, secs = divmod(max(0, int(round(seconds))), 60)
    return f"{minutes} min {secs:02d} s" if minutes else f"{secs} s"


def describe(seconds: int, size_bytes: int) -> str:
    return f"{describe_duration(seconds)} · {describe_size(size_bytes)}"


def mp4_duration(path: Path) -> float | None:
    """Duração em segundos lida do cabeçalho do MP4 (caixa `mvhd`), sem abrir o vídeo."""
    try:
        with open(path, "rb") as fh:
            return _find_mvhd(fh, Path(path).stat().st_size)
    except (OSError, ValueError, struct.error):
        return None


def _find_mvhd(fh, end: int) -> float | None:
    while fh.tell() + 8 <= end:
        start = fh.tell()
        size, kind = struct.unpack(">I4s", fh.read(8))
        if size == 1:
            size = struct.unpack(">Q", fh.read(8))[0]
        elif size == 0:
            size = end - start
        if size < 8:
            return None
        if kind == b"moov":
            return _find_mvhd(fh, start + size)
        if kind == b"mvhd":
            version = fh.read(1)[0]
            fh.read(3)  # flags
            if version == 1:
                _, _, timescale, duration = struct.unpack(">QQIQ", fh.read(28))
            else:
                _, _, timescale, duration = struct.unpack(">IIII", fh.read(16))
            return duration / timescale if timescale else None
        fh.seek(start + size)
    return None


def list_recordings(folder: Path = RECORDINGS_DIR) -> list[Path]:
    try:
        return sorted(p for p in Path(folder).glob(f"*{SUFFIX}") if p.is_file())
    except OSError:
        return []


def purge_old(folder: Path = RECORDINGS_DIR, days: int = 0, now: datetime | None = None) -> int:
    """Apaga gravações com mais de `days` dias (mesma retenção do histórico; 0 = nunca)."""
    if days <= 0:
        return 0
    limit = (now or datetime.now()) - timedelta(days=days)
    removed = 0
    for path in list_recordings(folder):
        try:
            if datetime.fromtimestamp(path.stat().st_mtime) < limit:
                path.unlink()
                removed += 1
        except OSError:
            continue
    return removed


def _link(path: Path) -> str:
    from urllib.parse import quote

    return "file:///" + quote(str(Path(path).resolve()).replace("\\", "/").lstrip("/"))


def recent(folder: Path = RECORDINGS_DIR) -> list[Path]:
    """Mais recentes primeiro (é a ordem dos números do `/gravacoes`)."""
    return sorted(list_recordings(folder), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)


def report(folder: Path = RECORDINGS_DIR, limit: int = 20) -> str:
    items = recent(folder)
    if not items:
        return ("Nenhuma gravação da tela ainda. Use o botão ⏺ ao lado do 📷 ou **Gravar a tela** "
                "no menu da bandeja.")
    total = sum(p.stat().st_size for p in items)
    lines = [f"🎬 **Gravações da tela ({len(items)}, {describe_size(total)})**, as mais recentes primeiro:",
             "", "| Nº | Gravação | Duração | Tamanho |", "|---|---|---|---|"]
    for n, path in enumerate(items[:limit], 1):
        seconds = mp4_duration(path)
        duration = describe_duration(seconds) if seconds is not None else "?"
        lines.append(f"| {n} | [{path.name}]({_link(path)}) | {duration} | "
                     f"{describe_size(path.stat().st_size)} |")
    if len(items) > limit:
        lines.append(f"\n…e mais {len(items) - limit}. Veja todas em **Abrir pasta → Gravações da tela**.")
    lines.append("\n`/gravacoes enviar <nº> <e-mail> [| assunto]` manda por e-mail; "
                 "`/gravacoes apagar <nº>` apaga.")
    return "\n".join(lines)


def pick(folder: Path, number: str) -> Path | None:
    items = recent(folder)
    if not number.isdigit() or not 1 <= int(number) <= len(items):
        return None
    return items[int(number) - 1]


def command(arg: str, folder: Path = RECORDINGS_DIR,
            send: Callable[[Path, str, str], str] | None = None) -> str:
    """`/gravacoes`, `/gravacoes apagar <nº>`, `/gravacoes enviar <nº> <e-mail> [| assunto]`."""
    arg = arg.strip()
    if not arg:
        return report(folder)
    action, _, rest = arg.partition(" ")
    action, rest = action.lower(), rest.strip()
    number, _, rest = rest.partition(" ")
    if action not in ("apagar", "enviar"):
        return ("Uso: `/gravacoes` lista; `/gravacoes enviar <nº> <e-mail> [| assunto]`; "
                "`/gravacoes apagar <nº>`.")
    path = pick(folder, number)
    if path is None:
        return f"Não há gravação nº {number or '?'}. Veja os números com `/gravacoes`."
    if action == "apagar":
        try:
            path.unlink()
        except OSError as exc:
            return f"⚠ Não foi possível apagar {path.name}: {exc}"
        return f"🗑 Gravação {path.name} apagada."
    to, _, subject = rest.partition("|")
    if not to.strip():
        return "Informe o destinatário: `/gravacoes enviar 1 cliente@empresa.com | Assunto`"
    if send is None:
        return "Envio de e-mail indisponível."
    when = re.match(r"(\d{4})-(\d{2})-(\d{2})_(\d{2})(\d{2})", path.stem)
    stamp = f"{when[3]}/{when[2]}/{when[1]} {when[4]}:{when[5]}" if when else path.stem
    return send(path, to.strip(), " ".join(subject.split()) or f"Gravação da tela - {stamp}")
