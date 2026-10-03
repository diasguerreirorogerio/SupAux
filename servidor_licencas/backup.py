"""Backup e restauração do banco de licenças (SQLite).

O backup usa a API de backup do SQLite: gera uma cópia consistente com o servidor funcionando (sem
parar nada e sem arquivo pela metade). Cada cópia é conferida (`integrity_check`) antes de valer; as
mais antigas além do limite são apagadas. Guardar a cópia só no mesmo disco não protege de perder o
servidor: leve `backups/` para fora da máquina (veja o README).
"""
from __future__ import annotations

import shutil
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

PREFIX, SUFFIX = "licencas-", ".db"
DEFAULT_KEEP = 14


class BackupError(RuntimeError):
    """Backup ou restauração que não pode ser feito com segurança."""


def _read_only(path: Path):
    """Conexão só de leitura que FECHA ao sair (o `with` do sqlite3 só confirma a transação: no Windows a
    conexão esquecida segura o arquivo e impede apagar ou renomear)."""
    return closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True))


def _integrity_ok(path: Path) -> bool:
    try:
        with _read_only(path) as db:
            return db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    except sqlite3.Error:
        return False


def _has_licenses_table(path: Path) -> bool:
    try:
        with _read_only(path) as db:
            return db.execute("SELECT 1 FROM sqlite_master WHERE name = 'licencas'").fetchone() is not None
    except sqlite3.Error:
        return False


def list_backups(folder: Path) -> list[Path]:
    """Backups da pasta, do mais antigo para o mais novo."""
    return sorted(p for p in Path(folder).glob(f"{PREFIX}*{SUFFIX}") if p.is_file())


def backup_database(db_path: Path, dest_dir: Path, keep: int = DEFAULT_KEEP,
                    now: datetime | None = None) -> Path:
    """Copia o banco para `dest_dir/licencas-AAAAmmdd-HHMMSS.db`, confere a cópia e poda as antigas."""
    db_path, dest_dir = Path(db_path), Path(dest_dir)
    if keep < 1:
        raise BackupError("o número de cópias a guardar precisa ser 1 ou mais")
    if not db_path.is_file():
        raise BackupError(f"banco não encontrado: {db_path}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    target, counter = dest_dir / f"{PREFIX}{stamp}{SUFFIX}", 1
    while target.exists():  # dois backups no mesmo segundo não se sobrescrevem
        target = dest_dir / f"{PREFIX}{stamp}-{counter}{SUFFIX}"
        counter += 1
    temp = target.with_suffix(".parcial")
    try:
        with _read_only(db_path) as source, closing(sqlite3.connect(str(temp))) as copy:
            source.backup(copy)
        if not _integrity_ok(temp):
            raise BackupError("a cópia gerada não passou na conferência de integridade; nada foi guardado")
        temp.replace(target)
    except sqlite3.Error as exc:
        raise BackupError(f"não consegui copiar o banco: {exc}") from exc
    finally:
        temp.unlink(missing_ok=True)
    for old in list_backups(dest_dir)[:-keep]:
        old.unlink(missing_ok=True)
    return target


def restore_database(backup_file: Path, db_path: Path, force: bool = False,
                     now: datetime | None = None) -> Path | None:
    """Restaura o banco a partir de um backup. Devolve a cópia de segurança do banco anterior (se havia).

    Recusa um arquivo que não seja um banco de licenças íntegro e só substitui um banco existente com
    `force`, guardando antes o atual ao lado, com o sufixo `.antes-da-restauracao`."""
    backup_file, db_path = Path(backup_file), Path(db_path)
    if not backup_file.is_file():
        raise BackupError(f"backup não encontrado: {backup_file}")
    if not _integrity_ok(backup_file) or not _has_licenses_table(backup_file):
        raise BackupError("o arquivo não é um backup íntegro do banco de licenças; nada foi alterado")
    safety = None
    if db_path.exists():
        if not force:
            raise BackupError(f"já existe um banco em {db_path}; use --forcar para substituí-lo "
                              "(o atual é guardado antes)")
        stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
        safety = db_path.with_name(f"{db_path.name}.antes-da-restauracao-{stamp}")
        shutil.copy2(db_path, safety)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    temp = db_path.with_suffix(".restaurando")
    try:
        shutil.copy2(backup_file, temp)
        temp.replace(db_path)
    finally:
        temp.unlink(missing_ok=True)
    for extra in (db_path.with_name(db_path.name + "-wal"), db_path.with_name(db_path.name + "-shm")):
        extra.unlink(missing_ok=True)  # restos do banco antigo não podem se misturar ao restaurado
    return safety
