"""Monitores: consultas salvas que rodam sozinhas e avisam quando algo aparece.

    /monitorar bloqueios 5m
    /monitorar sessoes_lentas 10m minutos=5
    /monitores                  (lista)
    /monitores parar bloqueios

Cada monitor roda a consulta salva (sempre read-only, pela mesma validação) no
intervalo pedido. Avisa quando ela passa a retornar linhas ou quando o
resultado muda, e avisa de novo quando volta a ficar vazia. Ficam em
`data/monitores.json`; a bandeja dispara a verificação e o worker do chat
executa (fora da thread da interface).
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from core import appdb, storage
from tools import database_tools as db
from tools import saved_queries as saved

log = logging.getLogger(__name__)

MONITORS_FILE = Path("data/monitores.json")
MAX_MONITORS = 10
MIN_INTERVAL_MIN = 1
MAX_ALERT_ROWS = 10
_LOCK = threading.Lock()
_INTERVAL = re.compile(r"^(?:(\d+)\s*h)?\s*(?:(\d+)\s*(?:m|min)?)?$", re.IGNORECASE)

USAGE = ("Uso: `/monitorar <consulta salva> <intervalo> [param=valor ...]`. "
         "Ex.: `/monitorar bloqueios 5m`. Veja as consultas em `/consultas`.")


@dataclass
class Monitor:
    name: str
    interval_min: int
    params: dict = field(default_factory=dict)
    last_run: str = ""        # ISO; vazio = nunca rodou
    last_rows: int = 0
    last_signature: str = ""  # hash do resultado, para avisar só quando muda
    last_error: str = ""

    def due(self, now: datetime) -> bool:
        if not self.last_run:
            return True
        return now >= datetime.fromisoformat(self.last_run) + timedelta(minutes=self.interval_min)


def parse_interval(spec: str) -> int:
    spec = spec.strip().lower()
    match = _INTERVAL.match(spec)
    if not spec or not match or not any(match.groups()):
        raise ValueError(f"intervalo inválido `{spec}` (use `5m`, `30m`, `1h`)")
    minutes = int(spec) if spec.isdigit() else int(match.group(1) or 0) * 60 + int(match.group(2) or 0)
    if minutes < MIN_INTERVAL_MIN:
        raise ValueError(f"o intervalo mínimo é {MIN_INTERVAL_MIN} minuto")
    if minutes > 24 * 60:
        raise ValueError("o intervalo máximo é 24h")
    return minutes


class MonitorStore:
    """Monitores do analista: no banco do SupAux (quando há) ou em `data/monitores.json`."""

    def __init__(self, path: Path | None = None, db=None) -> None:
        self.path = path or MONITORS_FILE
        self._db_fixed = db
        self._use_default_db = path is None or path == MONITORS_FILE

    @property
    def db(self):
        if self._db_fixed is not None:
            return self._db_fixed
        return appdb.current() if self._use_default_db else None

    @staticmethod
    def _from_row(r: dict) -> Monitor:
        return Monitor(r["nome"], int(r["intervalo_min"]), dict(r["params"]), r["ultima_execucao"],
                       int(r["ultimas_linhas"]), r["assinatura"], r["ultimo_erro"])

    def _db_save(self, db, m: Monitor, tx=None) -> None:
        from psycopg.types.json import Jsonb

        run = (tx or db).execute
        run("INSERT INTO monitores (analista, nome, intervalo_min, params, ultima_execucao, ultimas_linhas, "
            "assinatura, ultimo_erro) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (analista, nome) DO UPDATE SET intervalo_min = excluded.intervalo_min, "
            "params = excluded.params, ultima_execucao = excluded.ultima_execucao, "
            "ultimas_linhas = excluded.ultimas_linhas, assinatura = excluded.assinatura, "
            "ultimo_erro = excluded.ultimo_erro",
            (db.analyst, m.name, m.interval_min, Jsonb(m.params), m.last_run, m.last_rows,
             m.last_signature, m.last_error))

    def load(self) -> list[Monitor]:
        db = self.db
        if db is not None:
            try:
                return [self._from_row(r) for r in db.query(
                    "SELECT * FROM monitores WHERE analista = %s ORDER BY nome", (db.analyst,))]
            except appdb.AppDbError as exc:
                log.warning("Monitores do banco indisponíveis: %s", exc)
        with _LOCK:
            return self._read()

    def _read(self) -> list[Monitor]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return [Monitor(**item) for item in data]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, TypeError) as exc:
            log.warning("Arquivo de monitores ilegível (%s): %s", self.path, exc)
            return []

    def _write(self, items: list[Monitor]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps([asdict(m) for m in items], ensure_ascii=False, indent=1),
                       encoding="utf-8")
        tmp.replace(self.path)

    def upsert(self, monitor: Monitor) -> bool:
        """Grava; devolve False se já havia um monitor com esse nome (foi substituído)."""
        db = self.db
        if db is not None:
            try:
                with db.transaction() as tx:
                    existed = tx.one("SELECT 1 AS x FROM monitores WHERE analista = %s AND nome = %s",
                                     (db.analyst, monitor.name)) is not None
                    self._db_save(db, monitor, tx)
                return not existed
            except appdb.AppDbError as exc:
                log.warning("Monitor gravado em arquivo (banco indisponível): %s", exc)
        with _LOCK:
            items = self._read()
            existed = any(m.name == monitor.name for m in items)
            items = [m for m in items if m.name != monitor.name] + [monitor]
            self._write(items)
            return not existed

    def remove(self, name: str) -> bool:
        db = self.db
        if db is not None:
            try:
                return db.execute("DELETE FROM monitores WHERE analista = %s AND nome = %s",
                                  (db.analyst, name)) > 0
            except appdb.AppDbError as exc:
                log.warning("Não foi possível remover no banco: %s", exc)
        with _LOCK:
            items = self._read()
            kept = [m for m in items if m.name != name]
            if len(kept) != len(items):
                self._write(kept)
            return len(kept) != len(items)

    def update(self, monitor: Monitor) -> None:
        """Atualiza o estado sem ressuscitar um monitor removido nesse meio-tempo."""
        db = self.db
        if db is not None:
            try:
                db.execute("UPDATE monitores SET intervalo_min = %s, ultima_execucao = %s, ultimas_linhas = %s, "
                           "assinatura = %s, ultimo_erro = %s WHERE analista = %s AND nome = %s",
                           (monitor.interval_min, monitor.last_run, monitor.last_rows, monitor.last_signature,
                            monitor.last_error, db.analyst, monitor.name))
                return
            except appdb.AppDbError as exc:
                log.warning("Monitor atualizado em arquivo (banco indisponível): %s", exc)
        with _LOCK:
            items = self._read()
            if any(m.name == monitor.name for m in items):
                self._write([monitor if m.name == monitor.name else m for m in items])


@storage.importer("monitores")
def import_file(db, data_dir: Path) -> int:
    path = data_dir / MONITORS_FILE.name
    if not storage.begin(db, path):
        return 0
    items = MonitorStore(path)._read()
    store = MonitorStore(db=db)
    with db.transaction() as tx:
        for m in items:
            store._db_save(db, m, tx)
    storage.finish(db, path)
    return len(items)


def _signature(result: db.QueryResult) -> str:
    return hashlib.sha1(repr((result.columns, result.rows)).encode("utf-8")).hexdigest()[:16]


def create(store: MonitorStore, arg: str, queries: dict[str, saved.SavedQuery]) -> str:
    parts = arg.split()
    if len(parts) < 2:
        return USAGE
    name, interval, rest = parts[0], parts[1], " ".join(parts[2:])
    query = queries.get(name)
    if query is None:
        return f"⚠ Consulta `{name}` não encontrada. " + USAGE
    try:
        minutes = parse_interval(interval)
        _, params = saved.parse_run_args(f"{name} {rest}")
    except (ValueError, db.QueryRejected) as exc:
        return f"⚠ {exc}. " + USAGE
    missing = [p for p in query.params if p not in params]
    if missing:
        return (f"⚠ A consulta `{name}` precisa de: " + ", ".join(f"`{p}=…`" for p in missing)
                + f". Ex.: `/monitorar {name} {interval} "
                + " ".join(f"{p}=valor" for p in missing) + "`")
    if len(store.load()) >= MAX_MONITORS and all(m.name != name for m in store.load()):
        return f"⚠ Limite de {MAX_MONITORS} monitores. Pare algum com `/monitores parar <nome>`."
    is_new = store.upsert(Monitor(name, minutes, params))
    verb = "Monitorando" if is_new else "Monitor atualizado:"
    return (f"🔔 {verb} `{name}` a cada {minutes} min. Aviso na bandeja quando retornar "
            "linhas ou o resultado mudar. Veja em `/monitores`.")


def report(store: MonitorStore, arg: str = "") -> str:
    words = arg.split()
    if words and words[0].lower() in ("parar", "remover", "cancelar"):
        if len(words) < 2:
            return "Uso: `/monitores parar <nome>`"
        return (f"🔕 Monitor `{words[1]}` parado." if store.remove(words[1])
                else f"Não há monitor `{words[1]}` (veja `/monitores`).")
    items = store.load()
    if not items:
        return "Nenhum monitor ativo. " + USAGE
    lines = ["| Consulta | A cada | Última execução | Situação |", "|---|---|---|---|"]
    for m in items:
        when = datetime.fromisoformat(m.last_run).strftime("%d/%m %H:%M") if m.last_run else "—"
        if m.last_error:
            status = "⚠ " + m.last_error[:80].replace("|", "/")
        elif not m.last_run:
            status = "aguardando"
        else:
            status = f"🔴 {m.last_rows} linha(s)" if m.last_rows else "🟢 vazio"
        params = " ".join(f"{k}={v}" for k, v in m.params.items())
        label = f"`{m.name}`" + (f" {params}" if params else "")
        lines.append(f"| {label} | {m.interval_min} min | {when} | {status} |")
    return "\n".join(lines) + "\n\nPare com `/monitores parar <nome>`."


def run_due(store: MonitorStore, cfg: db.DbConfig, queries: dict[str, saved.SavedQuery],
            now: datetime | None = None) -> list[str]:
    """Executa os monitores vencidos e devolve os avisos (Markdown) a mostrar."""
    now = now or datetime.now()
    alerts = []
    for monitor in store.load():
        if not monitor.due(now):
            continue
        monitor.last_run = now.isoformat(timespec="seconds")
        try:
            result = saved.run_saved(monitor.name, monitor.params, cfg, queries)
        except db.DatabaseUnavailable as exc:
            # banco fora do ar: registra, mas não enche a bandeja de avisos repetidos
            monitor.last_error = f"banco indisponível: {exc}"
            store.update(monitor)
            continue
        except Exception as exc:  # noqa: BLE001 - consulta removida, erro SQL...
            error = str(exc).strip() or exc.__class__.__name__
            if error != monitor.last_error:
                alerts.append(f"⚠ Monitor `{monitor.name}` falhou: {error}")
            monitor.last_error = error
            store.update(monitor)
            continue
        monitor.last_error = ""
        rows, signature = len(result.rows), _signature(result)
        if rows and signature != monitor.last_signature:
            shown = db.QueryResult(result.columns, result.rows[:MAX_ALERT_ROWS],
                                   result.truncated or rows > MAX_ALERT_ROWS)
            alerts.append(f"🔔 **Monitor `{monitor.name}`:** {rows} linha(s) às "
                          f"{now:%H:%M}\n\n{shown.to_markdown()}")
        elif not rows and monitor.last_rows:
            alerts.append(f"✅ **Monitor `{monitor.name}`:** voltou a ficar vazio às {now:%H:%M}.")
        monitor.last_rows, monitor.last_signature = rows, signature if rows else ""
        store.update(monitor)
    return alerts
