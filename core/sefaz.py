"""Situação da SEFAZ (`/sefaz`) e o vigia que avisa quando a NF-e ou a NFC-e cai.

    /sefaz              situação agora (NF-e e NFC-e da UF configurada, padrão GO)
    /sefaz vigiar [min] confere sozinho a cada N minutos (padrão 10) e avisa quando muda
    /sefaz parar        desliga o vigia

Sem certificado digital não dá para chamar o serviço de status da SEFAZ (ele exige o
certificado do contribuinte). Então o SupAux usa o que é público:

- **NF-e (modelo 55):** a tabela do Portal Nacional da NF-e (disponibilidade.aspx), com a
  bolinha verde, amarela ou vermelha de cada serviço da UF.
- **NFC-e (modelo 65):** o portal nacional não mostra a NFC-e. O SupAux confere se o
  servidor da SEFAZ da UF responde (só a conexão: nada é enviado, e o servidor pede o
  certificado, o que já mostra que está no ar).

Se o portal e o servidor falharem ao mesmo tempo, o mais provável é a internet daqui:
a situação fica "sem informação" e o vigia não avisa nada.

Os avisos do vigia vão para o chat, para a bandeja e para o celular (`/celular`, tipo
"monitores"), como os monitores de consulta.
"""
from __future__ import annotations

import html as html_mod
import logging
import re
import socket
import ssl
import time
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta

log = logging.getLogger(__name__)

PORTAL_URL = "https://www.nfe.fazenda.gov.br/portal/disponibilidade.aspx"
# serviço de status da NFC-e por UF (o mesmo servidor atende a NF-e nessas UFs)
NFCE_STATUS_URLS = {
    "GO": "https://nfe.sefaz.go.gov.br/nfe/services/NFeStatusServico4",
}
TIMEOUT_S = 15
SLOW_S = 8
DEFAULT_WATCH_MIN = 10
MIN_WATCH_MIN = 5
MAX_WATCH_MIN = 120

OK, UNSTABLE, DOWN, UNKNOWN = "ok", "instavel", "fora", "desconhecido"
ICONS = {OK: "🟢", UNSTABLE: "🟡", DOWN: "🔴", UNKNOWN: "⚪"}
LABELS = {OK: "no ar", UNSTABLE: "instável", DOWN: "fora do ar", UNKNOWN: "sem informação"}
# serviços cuja bolinha vermelha param a emissão
CRITICAL = ("autoriza", "status")

_COLORS = {"verde": OK, "amarel": UNSTABLE, "vermelh": DOWN}
_IMG = re.compile(r"bola_(verde|amarel[ao]?|vermelh[ao]?)", re.IGNORECASE)


@dataclass
class Part:
    state: str
    detail: str


@dataclass
class Status:
    uf: str
    nfe: Part
    nfce: Part
    checked_at: datetime = field(default_factory=datetime.now)


# --------------------------------- rede ------------------------------------ #
def http_get(url: str, timeout: float = TIMEOUT_S, verify: bool = True) -> tuple[int, bytes]:
    """GET simples; devolve (código HTTP, corpo). Um erro HTTP também é uma resposta."""
    context = ssl.create_default_context()
    if not verify:  # só para conferir se o servidor responde: nada sigiloso vai nem volta
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    request = urllib.request.Request(url, headers={"User-Agent": "SupAux"})
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context))
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, response.read(512 * 1024)
    except urllib.error.HTTPError as exc:
        return exc.code, b""


def _is_timeout(exc: BaseException) -> bool:
    reason = getattr(exc, "reason", exc)
    return isinstance(reason, (socket.timeout, TimeoutError)) or "timed out" in str(reason)


def _cert_error(exc: BaseException) -> bool:
    return isinstance(getattr(exc, "reason", exc), ssl.SSLCertVerificationError)


# -------------------------------- portal ----------------------------------- #
def _text(cell: str) -> str:
    return re.sub(r"\s+", " ", html_mod.unescape(re.sub(r"<[^>]+>", " ", cell))).strip()


def parse_portal(page: str, uf: str) -> Part:
    """Lê a linha da UF na tabela de disponibilidade do Portal Nacional da NF-e."""
    headers: list[str] = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.IGNORECASE | re.DOTALL):
        if not headers:
            ths = re.findall(r"<th[^>]*>(.*?)</th>", row, re.IGNORECASE | re.DOTALL)
            if ths:
                headers = [_text(t) for t in ths]
                continue
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.IGNORECASE | re.DOTALL)
        if not cells or _text(cells[0]).upper() != uf.upper():
            continue
        services = []  # (nome do serviço, estado)
        for index, cell in enumerate(cells[1:], start=1):
            match = _IMG.search(cell)
            if not match:
                continue
            color = match.group(1).lower()
            state = next(s for prefix, s in _COLORS.items() if color.startswith(prefix))
            name = headers[index] if index < len(headers) else f"serviço {index}"
            services.append((re.sub(r"\s*\d+$", "", name) or f"serviço {index}", state))
        if not services:
            return Part(UNKNOWN, f"a linha de {uf} no portal não tem as bolinhas de situação")
        down = [n for n, s in services if s == DOWN]
        unstable = [n for n, s in services if s == UNSTABLE]
        critical = [n for n in down if any(key in _fold(n) for key in CRITICAL)]
        if critical:
            return Part(DOWN, "vermelho no portal: " + ", ".join(down))
        if down or unstable:
            parts = []
            if down:
                parts.append("vermelho: " + ", ".join(down))
            if unstable:
                parts.append("amarelo: " + ", ".join(unstable))
            return Part(UNSTABLE, "portal mostra " + "; ".join(parts))
        return Part(OK, f"todos os {len(services)} serviços verdes no portal")
    return Part(UNKNOWN, f"o portal não mostrou a linha de {uf}")


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def check_portal(uf: str, get=None) -> tuple[Part, bool]:
    """(situação da NF-e, o portal respondeu?)."""
    get = get or http_get
    try:
        try:
            code, body = get(PORTAL_URL, TIMEOUT_S, True)
        except urllib.error.URLError as exc:
            if not _cert_error(exc):
                raise
            # alguns Windows não reconhecem a cadeia do portal; é informação pública
            code, body = get(PORTAL_URL, TIMEOUT_S, False)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        why = "não respondeu a tempo" if _is_timeout(exc) else str(getattr(exc, "reason", exc))
        return Part(UNKNOWN, f"o Portal Nacional da NF-e {why}"), False
    if code >= 400:
        return Part(UNKNOWN, f"o Portal Nacional da NF-e respondeu {code}"), True
    return parse_portal(body.decode("utf-8", "replace"), uf), True


# ------------------------------- servidor ---------------------------------- #
def probe(url: str, get=None, clock=time.monotonic) -> Part:
    """Confere se o servidor da SEFAZ responde (sem certificado: só a conexão)."""
    get = get or http_get
    start = clock()
    try:
        code, _ = get(url, TIMEOUT_S, False)
    except ssl.SSLError:
        return Part(OK, "o servidor respondeu (pediu o certificado digital, como esperado)")
    except (urllib.error.URLError, OSError, ValueError) as exc:
        if isinstance(getattr(exc, "reason", None), ssl.SSLError):
            return Part(OK, "o servidor respondeu (pediu o certificado digital, como esperado)")
        if _is_timeout(exc):
            return Part(DOWN, f"o servidor não respondeu em {TIMEOUT_S} s")
        return Part(DOWN, f"o servidor não respondeu ({getattr(exc, 'reason', exc)})")
    elapsed = clock() - start
    if code in (502, 503, 504):
        return Part(DOWN, f"o servidor respondeu {code} (serviço indisponível)")
    if elapsed > SLOW_S:
        return Part(UNSTABLE, f"o servidor respondeu, mas demorou {elapsed:.0f} s")
    return Part(OK, f"o servidor respondeu em {elapsed * 1000:.0f} ms")


# ------------------------------- situação ---------------------------------- #
def uf_of(settings) -> str:
    return (str(getattr(settings, "sefaz_uf", "GO")).strip().upper() or "GO")[:4]


def nfce_url(settings) -> str:
    custom = str(getattr(settings, "sefaz_nfce_url", "")).strip()
    return custom if custom.lower().startswith(("http://", "https://")) else NFCE_STATUS_URLS.get(uf_of(settings), "")


def check(settings, get=None, clock=time.monotonic, now: datetime | None = None) -> Status:
    uf = uf_of(settings)
    nfe, portal_answered = check_portal(uf, get)
    url = nfce_url(settings)
    if url:
        nfce = probe(url, get, clock)
        if nfce.state == DOWN and not portal_answered and "não respondeu" in nfce.detail:
            nfce = Part(UNKNOWN, "nem o portal nem o servidor da SEFAZ responderam: confira a internet "
                                 "deste computador")
    else:
        nfce = Part(UNKNOWN, f"sem endereço da NFC-e de {uf}: informe em Configurações → Fiscal")
    return Status(uf, nfe, nfce, now or datetime.now())


def report(status: Status, watch_min: int = 0) -> str:
    lines = [f"🧾 **SEFAZ {status.uf}** às {status.checked_at:%H:%M}", ""]
    for name, part in (("NF-e", status.nfe), ("NFC-e", status.nfce)):
        lines.append(f"- {ICONS[part.state]} **{name}:** {LABELS[part.state]} ({part.detail})")
    lines.append("")
    if status.nfe.state == UNKNOWN or status.nfce.state == UNKNOWN:
        lines.append("*Sem certificado digital, o SupAux só vê o portal público e se o servidor responde.*")
    if watch_min:
        lines.append(f"🔔 Vigiando a cada {watch_min} min (`/sefaz parar` desliga).")
    else:
        lines.append(f"`/sefaz vigiar` confere sozinho a cada {DEFAULT_WATCH_MIN} min e avisa no celular "
                     "quando cair ou voltar.")
    return "\n".join(lines)


# --------------------------------- vigia ----------------------------------- #
class Watch:
    """Guarda a última situação conhecida (em memória) e diz quando avisar."""

    def __init__(self) -> None:
        self.last_run: datetime | None = None
        self.known: dict[str, str] = {}  # "NF-e"/"NFC-e" -> último estado conhecido (sem "desconhecido")

    def due(self, minutes: int, now: datetime) -> bool:
        return minutes > 0 and (self.last_run is None or now >= self.last_run + timedelta(minutes=minutes))

    def alerts(self, status: Status) -> list[str]:
        """Mensagens para o que mudou. Na primeira conferência só avisa se não está no ar."""
        out = []
        for name, part in (("NF-e", status.nfe), ("NFC-e", status.nfce)):
            if part.state == UNKNOWN:
                continue  # sem informação (internet daqui?) não muda nada nem avisa
            before = self.known.get(name)
            self.known[name] = part.state
            if before == part.state or (before is None and part.state == OK):
                continue
            when = f"{status.checked_at:%H:%M}"
            if part.state == OK:
                out.append(f"✅ **SEFAZ {status.uf}: {name} voltou ao normal** às {when} ({part.detail}).")
            else:
                out.append(f"{ICONS[part.state]} **SEFAZ {status.uf}: {name} {LABELS[part.state]}** às "
                           f"{when} ({part.detail}). Veja com `/sefaz`.")
        return out


def run_due(watch: Watch, settings, get=None, now: datetime | None = None) -> list[str]:
    now = now or datetime.now()
    minutes = int(getattr(settings, "sefaz_watch_minutes", 0) or 0)
    if not watch.due(minutes, now):
        return []
    watch.last_run = now
    try:
        return watch.alerts(check(settings, get, now=now))
    except Exception:  # noqa: BLE001 - o vigia nunca derruba o ciclo dos monitores
        log.exception("Falha ao conferir a SEFAZ")
        return []


def command(arg: str, settings, watch: Watch, get=None) -> str:
    """`/sefaz [vigiar [min]|parar]`. Grava a escolha do vigia nas configurações."""
    words = arg.lower().split()
    if words and words[0] in ("parar", "desligar", "pare"):
        settings.sefaz_watch_minutes = 0
        _save(settings)
        return "🔕 Vigia da SEFAZ desligado."
    if words and words[0] in ("vigiar", "monitorar", "vigia"):
        minutes = DEFAULT_WATCH_MIN
        if len(words) > 1:
            digits = re.sub(r"\D", "", words[1])
            if not digits:
                return f"Uso: `/sefaz vigiar [minutos]` (de {MIN_WATCH_MIN} a {MAX_WATCH_MIN})."
            minutes = int(digits)
        minutes = max(MIN_WATCH_MIN, min(MAX_WATCH_MIN, minutes))
        settings.sefaz_watch_minutes = minutes
        _save(settings)
        watch.last_run = None  # confere já no próximo ciclo
        return (f"🔔 Vigiando a SEFAZ {uf_of(settings)} a cada {minutes} min. Quando a NF-e ou a NFC-e "
                "cair ou voltar, aviso aqui, na bandeja e no celular (`/celular`). `/sefaz parar` desliga.")
    if words:
        return "Uso: `/sefaz`, `/sefaz vigiar [minutos]` ou `/sefaz parar`."
    status = check(settings, get)
    watch.alerts(status)  # a consulta manual também atualiza o que o vigia conhece
    return report(status, int(getattr(settings, "sefaz_watch_minutes", 0) or 0))


def _save(settings) -> None:
    try:
        settings.save()
    except Exception:  # noqa: BLE001 - nos testes as configurações não têm QSettings
        log.debug("Não foi possível gravar as configurações", exc_info=True)
