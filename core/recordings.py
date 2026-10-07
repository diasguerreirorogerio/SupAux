"""Gravações de tela do atendimento (`data/gravacoes/`): nomes, descrição e retenção.

A gravação em si é feita pela interface (gui/screen_recorder.py). Aqui fica o que não depende
do Qt, para valer também nos testes e na limpeza ao abrir o SupAux.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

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


def describe(seconds: int, size_bytes: int) -> str:
    minutes, secs = divmod(max(0, int(seconds)), 60)
    duration = f"{minutes} min {secs:02d} s" if minutes else f"{secs} s"
    if size_bytes >= 1024 * 1024:
        size_text = f"{size_bytes / (1024 * 1024):.1f} MB".replace(".", ",")
    else:
        size_text = f"{max(1, round(size_bytes / 1024))} KB"
    return f"{duration} · {size_text}"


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
