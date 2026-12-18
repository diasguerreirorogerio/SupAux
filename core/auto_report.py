"""Relatório mensal automático: o `/relatorio` do mês que passou sai sozinho no dia 1.

Ligado em Configurações → E-mail / Chamados → Relatório mensal automático:

    E-mail            o relatório no corpo e a planilha com um atendimento por linha anexada,
                      para o destinatário escolhido (vazio = o destinatário padrão do e-mail)
    Celular           um resumo curto pelo Telegram/WhatsApp do `/celular`
    E-mail e celular  os dois

O envio automático não pede confirmação a cada mês: ligar a opção e escolher o destinatário é a
confirmação. Os domínios permitidos do e-mail continuam valendo. Se o computador estiver desligado
no dia 1, sai na primeira vez que o SupAux abrir depois (a partir das 7h). Se o envio falhar, tenta
de novo de hora em hora e avisa no chat. O primeiro relatório sai no dia 1 seguinte a ligar a opção.

    /relatorio automatico          mostra como está e qual foi o último enviado
    /relatorio automatico agora    manda já o do mês passado (o e-mail pede confirmação, como sempre)

O que já foi enviado fica em `data/relatorio_automatico.json` (neste computador).
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

STATE_FILE = Path("data/relatorio_automatico.json")
CHANNELS = {"": "desligado", "email": "e-mail", "celular": "celular", "ambos": "e-mail e celular"}
START_HOUR = 7
RETRY = timedelta(hours=1)
_ROW = re.compile(r"^\|\s*([^|]+?)\s*\|\s*(.+?)\s*\|\s*$")


def previous_month(now: datetime) -> str:
    first = now.replace(day=1)
    return (first - timedelta(days=1)).strftime("%Y-%m")


def channel(settings) -> str:
    value = str(getattr(settings, "auto_report_channel", "") or "").strip().lower()
    return value if value in CHANNELS else ""


def recipients(settings) -> str:
    return (str(getattr(settings, "auto_report_to", "") or "").strip()
            or str(getattr(settings, "email_default_to", "") or "").strip())


def phone_summary(text: str) -> str:
    """O relatório em poucas linhas para o celular (os avisos do celular são curtos)."""
    lines = text.splitlines()
    title = lines[0].lstrip("# ").strip() if lines else "Relatório"
    rows = []
    for line in lines[1:]:
        match = _ROW.match(line)
        if not match or match.group(1) in ("Indicador", "---") or set(match.group(1)) <= {"-"}:
            continue
        name, value = match.groups()
        if name in ("Comandos usados", "Uso da IA", "Soluções salvas na base"):
            continue
        rows.append(f"{name}: {value}")
    body = "\n".join(rows[:8])
    return f"📊 {title}\n{body}\nO relatório completo está no SupAux: /relatorio anterior"


@dataclass
class State:
    path: Path = STATE_FILE
    last: str = ""          # último mês enviado (ou visto ao ligar a opção), "2026-11"
    last_try: str = ""      # ISO do último envio que falhou (para tentar de novo de hora em hora)
    failed_alerted: str = ""  # mês cuja falha já foi avisada no chat
    sent_to: str = ""
    loaded: bool = field(default=False, repr=False)

    def load(self) -> "State":
        if self.loaded:
            return self
        self.loaded = True
        try:
            data = json.loads(Path(self.path).read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self.last = str(data.get("ultimo", "") or "")
                self.last_try = str(data.get("ultima_tentativa", "") or "")
                self.failed_alerted = str(data.get("falha_avisada", "") or "")
                self.sent_to = str(data.get("enviado_para", "") or "")
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            log.warning("Arquivo do relatório automático ilegível; começando de novo", exc_info=True)
        return self

    def save(self) -> None:
        try:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            Path(self.path).write_text(json.dumps(
                {"ultimo": self.last, "ultima_tentativa": self.last_try, "falha_avisada": self.failed_alerted,
                 "enviado_para": self.sent_to}, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            log.warning("Não consegui gravar o estado do relatório automático", exc_info=True)


BuildFn = Callable[[str], tuple[str, Path | None]]
EmailFn = Callable[[str, Path | None, str], str]
PhoneFn = Callable[[str], str]  # devolve '' quando foi, ou o motivo da falha


def send(key: str, settings, build: BuildFn, email: EmailFn, phone: PhoneFn) -> tuple[bool, list[str], str]:
    """Monta e envia o relatório do mês `key`. (algum canal foi?, para onde foi, problemas)."""
    which = channel(settings)
    text, attachment = build(key)
    if text.startswith("Nada registrado"):
        return True, [], "nada registrado"
    went, problems = [], []
    if which in ("email", "ambos"):
        to = recipients(settings)
        if not to:
            problems.append("e-mail: sem destinatário (Configurações → E-mail / Chamados)")
        else:
            result = email(text, attachment, to)
            if result.startswith("✅"):
                went.append(to)
            else:
                problems.append("e-mail: " + result.lstrip("⚠✋ ").strip())
    if which in ("celular", "ambos"):
        problem = phone(phone_summary(text))
        if problem:
            problems.append("celular: " + problem)
        else:
            went.append("celular")
    return bool(went), went, "; ".join(problems)


def run_due(state: State, settings, build: BuildFn, email: EmailFn, phone: PhoneFn,
            label: Callable[[str], str], now: datetime | None = None) -> list[str]:
    """Chamado de minuto em minuto (junto com os monitores). Nunca lança."""
    if not channel(settings):
        return []
    now = now or datetime.now()
    state.load()
    key = previous_month(now)
    if state.last >= key:
        return []
    if not state.last and now.day != 1:  # acabou de ligar: o primeiro sai no próximo dia 1
        state.last = key
        state.save()
        return []
    if now.hour < START_HOUR:
        return []
    if state.last_try:
        try:
            if now - datetime.fromisoformat(state.last_try) < RETRY:
                return []
        except ValueError:
            pass
    try:
        ok, went, problems = send(key, settings, build, email, phone)
    except Exception as exc:  # noqa: BLE001 - relatório automático nunca derruba o app
        log.warning("Falha no relatório automático", exc_info=True)
        ok, went, problems = False, [], f"erro inesperado: {exc}"
    if ok:
        state.last, state.last_try, state.sent_to = key, "", ", ".join(went)
        state.save()
        if not went:
            return []  # mês sem nada registrado: não há o que mandar
        extra = f" ⚠ Não foi: {problems}." if problems else ""
        return [f"📊 **Relatório de {label(key)} enviado** para {', '.join(went)}.{extra}"]
    state.last_try = now.isoformat(timespec="seconds")
    alert = []
    if state.failed_alerted != key:
        state.failed_alerted = key
        alert = [f"⚠ **O relatório automático de {label(key)} não saiu**: {problems}. "
                 "Tento de novo de hora em hora; `/relatorio automatico agora` manda na hora."]
    state.save()
    return alert


def status(state: State, settings, label: Callable[[str], str], now: datetime | None = None) -> str:
    which = channel(settings)
    state.load()
    if not which:
        return ("O relatório mensal automático está **desligado**. Ligue em Configurações → E-mail / Chamados → "
                "Relatório mensal automático: o relatório do mês sai sozinho no dia 1, por e-mail, celular ou os dois.")
    now = now or datetime.now()
    lines = [f"📊 **Relatório mensal automático**: ligado, por {CHANNELS[which]}."]
    if which in ("email", "ambos"):
        to = recipients(settings)
        lines.append(f"- E-mail para: {to}" if to else "- ⚠ E-mail sem destinatário (Configurações → E-mail / Chamados)")
    if state.last:
        lines.append(f"- Último: {label(state.last)}" + (f" (enviado para {state.sent_to})" if state.sent_to else ""))
    if state.last and state.last < previous_month(now):
        lines.append(f"- ⚠ Pendente: {label(previous_month(now))} (tento de novo de hora em hora)")
    next_first = (now.replace(day=1) + timedelta(days=32)).replace(day=1)
    lines.append(f"- Próximo: {label(previous_month(next_first))}, no dia {next_first:%d/%m/%Y}")
    lines.append("\n`/relatorio automatico agora` manda já o do mês passado.")
    return "\n".join(lines)
