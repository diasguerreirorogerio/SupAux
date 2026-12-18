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


# Arquivos e pastas de `data\\` que os importadores conhecem (o que sobra deles, com o banco ligado,
# foi gravado enquanto o banco estava fora do ar e ainda não entrou nele)
PENDING_FILES = ("lembretes.json", "feedback.jsonl", "uso_base.jsonl", "usage.json", "lacunas.json",
                 "monitores.json", "atalhos.txt", "consultas_executadas.jsonl", "satisfacao.jsonl")
PENDING_DIRS = ("conversas", "notas")


def pending_files(data_dir: Path = Path("data")) -> list[Path]:
    """Arquivos de dados ainda fora do banco (só faz sentido com o banco do SupAux ligado)."""
    found = [data_dir / name for name in PENDING_FILES if (data_dir / name).is_file()]
    for folder in PENDING_DIRS:
        try:
            found += sorted((data_dir / folder).glob("*.md"))
        except OSError:
            continue
    return found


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
    waiting = pending_files()
    if waiting:
        names = ", ".join(f"`{p.relative_to(Path('data')).as_posix()}`" for p in waiting[:5])
        more = f" e mais {len(waiting) - 5}" if len(waiting) > 5 else ""
        lines += ["", f"⏳ **{len(waiting)} arquivo(s) aguardando importação** ({names}{more}): gravados enquanto o "
                  "banco estava fora do ar. Entram sozinhos em até um minuto, ou agora com `/armazenamento migrar`."]
    lines += ["", "`/armazenamento migrar` importa os arquivos antigos de `data\\` · "
              "`/armazenamento exportar` salva uma cópia dos seus dados do banco em arquivos."]
    return "\n".join(lines)


def command(db: "appdb.AppDB | None", problem: str, settings, arg: str) -> str:
    arg = arg.strip().lower()
    if arg in ("", "status"):
        return report(db, problem, settings)
    if arg in ("migrar", "importar"):
        if db is None:
            return "Não há banco do SupAux ativo para receber os dados. " + report(db, problem, settings)
        return "📥 **Importação dos arquivos antigos**\n\n" + describe_import(migrate_all(db))
    if arg in ("exportar", "copia", "cópia", "backup"):
        from core import db_export

        try:
            return db_export.export_command(db)
        except appdb.AppDbError as exc:
            return f"⚠ Não foi possível exportar: {exc}."
    if arg == "testar":
        from core import diagnostics

        ok, msg = diagnostics.check_appdb(settings)
        return ("✔ " if ok else "✖ ") + msg
    return ("Uso: `/armazenamento` (situação), `/armazenamento testar`, `/armazenamento migrar` "
            "ou `/armazenamento exportar`.")


# ------------------------------- /meus-dados ------------------------------- #
_MINE = [  # (rótulo, tabela, coluna de data, condição, quem mais vê)
    ("Conversas", "conversas", "iniciada", "analista = %(me)s", "só você"),
    ("Lembretes", "lembretes", "quando", "analista = %(me)s", "só você"),
    ("Avaliações 👍/👎", "avaliacoes", "quando", "analista = %(me)s", "só você (o painel da equipe mostra a contagem)"),
    ("Notas de satisfação", "satisfacao", "quando", "analista = %(me)s",
     "você (o painel da equipe mostra só a média e a quantidade)"),
    ("Uso da base", "uso_base", "quando", "analista = %(me)s", "só você"),
    ("Notas de clientes", "notas", "quando", "analista = %(me)s", "toda a equipe, com o seu nome"),
    ("Consultas executadas", "consultas_executadas", "quando", "analista = %(me)s",
     "a auditoria da equipe (`/consultas-executadas equipe`)"),
    ("Recebidos de colegas", "caixa", "quando", "destinatario = %(me)s", "você e quem enviou"),
    ("Enviados para colegas", "caixa", "quando", "remetente = %(me)s", "você e quem recebeu"),
    ("Monitores", "monitores", None, "analista = %(me)s", "só você"),
    ("Atalhos", "atalhos", None, "analista = %(me)s", "só você"),
]


def my_data(db: "appdb.AppDB | None", settings) -> str:
    """O que o SupAux guarda sobre você, quem mais vê, por quanto tempo e como levar uma cópia."""
    keep = settings.history_retention_days
    retention = (f"Conversas, uso da base e gravações são apagadas depois de **{keep} dias**"
                 if keep else "Conversas e uso da base **não são apagadas** automaticamente")
    retention += " (Configurações → Geral → Apagar conversas com mais de)."
    if db is None:
        return ("🔒 **Seus dados no SupAux:** ficam neste computador, em arquivos na pasta `data\\` (conversas, "
                "lembretes, notas, avaliações, uso). Ninguém mais vê, a não ser o que você compartilha pela pasta "
                f"da equipe (notas e auditoria das consultas).\n\n{retention}\n\nA chave da OpenAI e as senhas ficam "
                "só no `.env` e nunca vão para o backup.")
    params = {"me": db.analyst}
    lines = [f"🔒 **Seus dados no banco do SupAux** (analista `{db.analyst}`)", "",
             "| O quê | Registros | Desde | Quem mais vê |", "|---|---|---|---|"]
    try:
        for label, table, column, where, visible in _MINE:
            first = f", min({column}) AS desde" if column else ""
            row = db.one(f"SELECT count(*) AS n{first} FROM {table} WHERE {where}", params) or {}
            n = int(row.get("n") or 0)
            if not n:
                continue
            since = row.get("desde")
            lines.append(f"| {label} | {n} | {since:%d/%m/%Y} | {visible} |" if since else
                         f"| {label} | {n} | — | {visible} |")
        months = db.scalar("SELECT count(*) FROM uso_ia WHERE analista = %(me)s", params)
        if months:
            lines.append(f"| Uso da IA (tokens por mês) | {months} mês(es) | — | só você |")
    except appdb.AppDbError as exc:
        return f"⚠ Não foi possível consultar o banco do SupAux: {exc}."
    if len(lines) == 4:
        lines.append("| (nada ainda) | 0 | — | — |")
    lines += ["", retention,
              "Leve uma cópia com `/armazenamento exportar` (ou no backup da bandeja). A chave da OpenAI e as "
              "senhas ficam só no `.env` deste computador; o conteúdo das suas conversas nunca aparece para colegas."]
    return "\n".join(lines)
