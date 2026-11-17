"""Backup dos dados do SupAux num arquivo .zip (menu da bandeja → Fazer backup).

Leva o que dá trabalho refazer: histórico, notas, consultas e modelos da equipe,
base de conhecimento (inclusive soluções salvas), lembretes, monitores,
avaliações e as configurações (em `configuracoes.json`, o mesmo formato de
Configurações → Importar).

Com o banco do SupAux ligado, vai também uma cópia dos SEUS dados de lá (pasta `banco/` do zip, no
formato dos arquivos de `data/`; ver `core/db_export.py`).

NUNCA inclui o `.env` (chave da OpenAI e senhas). Também ficam de fora o índice
da busca (`data/index`, recriado sozinho) e as planilhas exportadas.
"""
from __future__ import annotations

import logging
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from core.config import AppSettings, export_settings

log = logging.getLogger(__name__)

DATA_DIR = Path("data")
EXCLUDED_DIRS = {"index", "exportacoes"}
EXCLUDED_NAMES = {".env", "consultas_executadas.jsonl"}
SETTINGS_NAME = "configuracoes.json"


def _is_excluded(rel: Path) -> bool:
    return bool(rel.parts and rel.parts[0] in EXCLUDED_DIRS) or rel.name in EXCLUDED_NAMES \
        or rel.suffix == ".tmp" or rel.name.startswith("SupAux_backup_")


def _add_database_copy(zf: zipfile.ZipFile) -> int:
    """Seus dados do banco do SupAux em `banco/` (0 sem banco ou com ele fora do ar)."""
    from core import appdb, db_export

    db = appdb.current()
    if db is None:
        return 0
    with tempfile.TemporaryDirectory() as tmpdir:
        try:
            db_export.export_analyst(db, Path(tmpdir))
        except appdb.AppDbError as exc:
            log.warning("Backup sem a cópia do banco (indisponível): %s", exc)
            return 0
        files = sorted(p for p in Path(tmpdir).rglob("*") if p.is_file())
        for path in files:
            zf.write(path, (Path("banco") / path.relative_to(tmpdir)).as_posix())
    return len(files)


def create_backup(dest_dir: Path, settings: AppSettings, data_dir: Path = DATA_DIR,
                  now: datetime | None = None) -> tuple[Path, int]:
    """Cria `SupAux_backup_AAAA-MM-DD_HHMM.zip` em `dest_dir`. Devolve (arquivo, nº de itens)."""
    now = now or datetime.now()
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / f"SupAux_backup_{now:%Y-%m-%d_%H%M}.zip"
    n = 2
    while target.exists():
        target = dest_dir / f"SupAux_backup_{now:%Y-%m-%d_%H%M}_{n}.zip"
        n += 1
    count = 0
    data_root = data_dir.resolve()
    kb_dir = Path(settings.knowledge_base_dir)
    tmp = target.with_suffix(".zip.tmp")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            if data_dir.exists():
                for path in sorted(data_dir.rglob("*")):
                    rel = path.relative_to(data_dir)
                    if path.is_file() and not _is_excluded(rel):
                        zf.write(path, (Path("data") / rel).as_posix())
                        count += 1
            # base de conhecimento fora de data/ (pasta configurada em outro lugar)
            try:
                outside = kb_dir.exists() and data_root not in kb_dir.resolve().parents \
                    and kb_dir.resolve() != data_root
            except OSError:
                outside = False
            if outside:
                for path in sorted(kb_dir.rglob("*")):
                    if path.is_file() and path.name not in EXCLUDED_NAMES:
                        zf.write(path, (Path("base_de_conhecimento") / path.relative_to(kb_dir))
                                 .as_posix())
                        count += 1
            from_db = _add_database_copy(zf)
            count += from_db
            with tempfile.TemporaryDirectory() as tmpdir:
                cfg = Path(tmpdir) / SETTINGS_NAME
                export_settings(settings, cfg)
                zf.write(cfg, SETTINGS_NAME)
                count += 1
            zf.writestr("LEIA-ME.txt", (
                f"Backup do SupAux feito em {now:%d/%m/%Y %H:%M}.\r\n\r\n"
                "Para restaurar: extraia a pasta data/ dentro da pasta do SupAux e, em\r\n"
                "Configurações, use Importar… com o arquivo configuracoes.json.\r\n"
                "A chave da OpenAI e as senhas NÃO estão aqui: configure-as no .env.\r\n"
                + ("\r\nA pasta banco/ tem uma cópia dos seus dados do banco do SupAux. Só restaure\r\n"
                   "se o banco tiver perdido esses dados: copie o conteúdo de banco/ para data/ e\r\n"
                   "reabra o SupAux (sem isso, os registros entrariam em dobro).\r\n" if from_db else "")))
        tmp.replace(target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    log.info("Backup criado: %s (%s itens)", target, count)
    return target, count
