"""`/armazenamento`: situação do banco do SupAux e importação dos arquivos antigos.

Cada tipo de dado (lembretes, avaliações, conversas...) registra aqui um importador: lê os arquivos
de `data\\` e grava no banco. A importação é idempotente (um arquivo já importado não entra de novo),
então rodar `/armazenamento migrar` várias vezes é seguro.
"""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Callable

from core import appdb

log = logging.getLogger(__name__)

# nome -> função(db, data_dir) -> quantos registros entraram. Preenchido pelos módulos de dados.
IMPORTERS: dict[str, Callable[["appdb.AppDB", Path], int]] = {}


def importer(name: str):
    def register(func):
        IMPORTERS[name] = func
        return func
    return register


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def already_imported(db: "appdb.AppDB", path: Path) -> bool:
    return db.one("SELECT 1 AS x FROM arquivos_importados WHERE hash = %s", (file_hash(path),)) is not None


def mark_imported(db: "appdb.AppDB", path: Path) -> None:
    db.execute("INSERT INTO arquivos_importados (hash, origem) VALUES (%s, %s) ON CONFLICT DO NOTHING",
               (file_hash(path), str(path)))


def begin(db: "appdb.AppDB", path: Path) -> bool:
    """True se `path` existe e ainda não entrou no banco (se já entrou, só o tira do caminho)."""
    if not path.exists():
        return False
    if already_imported(db, path):
        retire(path)
        return False
    return True


def finish(db: "appdb.AppDB", path: Path) -> None:
    """Depois de importar: registra o arquivo e o guarda em `importados\\` (não é apagado)."""
    mark_imported(db, path)
    retire(path)


def retire(path: Path) -> Path | None:
    from datetime import datetime

    target_dir = path.parent / "importados"
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{path.stem}-{datetime.now():%Y%m%d-%H%M%S}{path.suffix}"
        path.replace(target)
        return target
    except OSError as exc:
        log.warning("Não foi possível guardar %s depois de importar: %s", path, exc)
        return None


def migrate_all(db: "appdb.AppDB", data_dir: Path = Path("data")) -> dict[str, int]:
    done: dict[str, int] = {}
    for name, func in IMPORTERS.items():
        try:
            done[name] = func(db, data_dir)
        except appdb.AppDbError:
            raise
        except Exception as exc:  # noqa: BLE001 - um tipo que falha não impede os outros
            log.warning("Importação de %s falhou: %s", name, exc)
            done[name] = -1
    return done


def describe_import(done: dict[str, int]) -> str:
    if not done:
        return "Não há nada para importar."
    lines = []
    for name, count in done.items():
        lines.append(f"- {name}: " + ("**falhou** (veja o log)" if count < 0 else
                                       f"{count} registro(s) importado(s)" if count else "nada novo"))
    return "\n".join(lines)


def report(db: "appdb.AppDB | None", problem: str, settings) -> str:
    cfg = appdb.AppDbConfig.from_settings(settings)
    if db is None:
        if not cfg.enabled:
            return ("🗄 **Armazenamento:** arquivos na pasta `data\\`. Para guardar tudo em um banco "
                    "PostgreSQL (e compartilhar com a equipe), preencha **Configurações → Banco do SupAux** "
                    "e a senha em `SUPAUX_APP_DB_PASSWORD` no `.env`. Veja `docs/BANCO_DE_DADOS.md`.")
        return (f"⚠ **Banco do SupAux fora do ar** — {problem or 'sem conexão'}.\n\n"
                f"Configurado: {cfg.describe()}. Enquanto isso o SupAux usa os arquivos em `data\\`. "
                "Teste em Configurações → Banco do SupAux e reabra o SupAux.")
    info = db.status()
    lines = [f"🗄 **Armazenamento:** banco PostgreSQL — {cfg.describe()}",
             f"- Servidor: {info['servidor']} · usuário `{info['usuario']}`"
             + (" · ⚠ superusuário (use um usuário só deste schema)" if info["superusuario"] else ""),
             f"- Esquema: versão {info['versao']} de {info['ultima']} · analista `{db.analyst}` em `{db.machine}`"]
    counts = {k: v for k, v in info["tabelas"].items() if k != "arquivos_importados"}
    if counts:
        lines += ["", "| Tabela | Linhas |", "|---|---|"] + [f"| {k} | {v} |" for k, v in counts.items()]
    lines += ["", "`/armazenamento migrar` importa para o banco os arquivos antigos de `data\\`."]
    return "\n".join(lines)


def command(db: "appdb.AppDB | None", problem: str, settings, arg: str) -> str:
    arg = arg.strip().lower()
    if arg in ("", "status"):
        return report(db, problem, settings)
    if arg in ("migrar", "importar"):
        if db is None:
            return "Não há banco do SupAux ativo para receber os dados. " + report(db, problem, settings)
        return "📥 **Importação dos arquivos antigos**\n\n" + describe_import(migrate_all(db))
    if arg == "testar":
        from core import diagnostics

        ok, msg = diagnostics.check_appdb(settings)
        return ("✔ " if ok else "✖ ") + msg
    return "Uso: `/armazenamento` (situação), `/armazenamento testar` ou `/armazenamento migrar`."
