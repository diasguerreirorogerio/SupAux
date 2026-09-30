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
    def __init__(self, path: Path = MONITORS_FILE) -> None:
        self.path = path

    def load(self) -> list[Monitor]:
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
        with _LOCK:
            items = self._read()
            existed = any(m.name == monitor.name for m in items)
            items = [m for m in items if m.name != monitor.name] + [monitor]
            self._write(items)
            return not existed

    def remove(self, name: str) -> bool:
        with _LOCK:
            items = self._read()
            kept = [m for m in items if m.name != name]
            if len(kept) != len(items):
                self._write(kept)
            return len(kept) != len(items)

    def update(self, monitor: Monitor) -> None:
        """Atualiza o estado sem ressuscitar um monitor removido nesse meio-tempo."""
        with _LOCK:
            items = self._read()
            if any(m.name == monitor.name for m in items):
                self._write([monitor if m.name == monitor.name else m for m in items])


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
