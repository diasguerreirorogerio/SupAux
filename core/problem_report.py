"""Pacote para relatar um problema do próprio SupAux (menu da bandeja).

Gera `SupAux_problema_AAAA-MM-DD_HHMM.zip` com o log do aplicativo, um teste do
ambiente (IA, banco, e-mail), a versão e as configurações. É feito para ser
enviado ao responsável pela ferramenta, então:

- NUNCA inclui o `.env`, conversas, notas ou a base de conhecimento;
- o log passa pelo mascaramento de dados pessoais (CPF, e-mail, telefone…);
- valores de segredos do ambiente (chave da OpenAI, senhas) são apagados do texto.
"""
from __future__ import annotations

import os
import platform
import re
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from core import diagnostics, llm_config
from core.config import APP_VERSION, AppSettings, export_settings
from core.privacy import mask_sensitive

LOG_NAMES = ("supaux.log", "supaux.log.1", "supaux.log.2")
MAX_LOG_BYTES = 2 * 1024 * 1024
_SECRET_VARS = re.compile(r"(KEY|PASSWORD|SECRET|TOKEN|DSN|AUTH)", re.IGNORECASE)


def _secrets() -> list[str]:
    return sorted({v for k, v in os.environ.items()
                   if _SECRET_VARS.search(k) and v and len(v) >= 6}, key=len, reverse=True)


def scrub(text: str) -> str:
    """Remove segredos do ambiente e mascara dados pessoais."""
    for secret in _secrets():
        text = text.replace(secret, "[SEGREDO REMOVIDO]")
    return mask_sensitive(text)


def environment_report(settings: AppSettings) -> str:
    def line(ok, what, detail):
        icon = {True: "OK  ", False: "FALHA", None: "AVISO"}[ok]
        return f"[{icon}] {what}: {detail}"

    lines = [f"SupAux {APP_VERSION} · Python {sys.version.split()[0]} · "
             f"{platform.system()} {platform.release()} ({platform.machine()})",
             f"Gerado em {datetime.now():%d/%m/%Y %H:%M}", ""]
    if llm_config.ai_configured(settings):
        ok, msg = diagnostics.check_openai(settings)
        lines.append(line(ok, f"IA ({llm_config.server_label(settings)})", msg))
    else:
        lines.append(line(None, "IA", llm_config.missing_reason(settings)))
    ok, msg = diagnostics.check_postgres(settings)
    lines.append(line(ok, f"Banco ({settings.active_db_profile})", msg))
    if settings.smtp_host:
        ok, msg = diagnostics.check_smtp(settings)
        lines.append(line(ok, "E-mail (SMTP)", msg))
    lines.append(line(Path(".env").exists() or None, "Arquivo .env",
                      "encontrado" if Path(".env").exists() else "não encontrado"))
    return "\n".join(lines)


def create_problem_report(dest_dir: Path, log_dir: Path, settings: AppSettings,
                          description: str = "", now: datetime | None = None,
                          env_report: str | None = None) -> Path:
    now = now or datetime.now()
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / f"SupAux_problema_{now:%Y-%m-%d_%H%M}.zip"
    n = 2
    while target.exists():
        target = dest_dir / f"SupAux_problema_{now:%Y-%m-%d_%H%M}_{n}.zip"
        n += 1
    report = env_report if env_report is not None else environment_report(settings)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("LEIA-ME.txt", (
            "Relato de problema do SupAux\r\n\r\n"
            f"O que aconteceu (informado pelo analista):\r\n{scrub(description) or '(não informado)'}"
            "\r\n\r\nConteúdo: ambiente.txt (testes de IA, banco e e-mail), configuracoes.json "
            "(sem senhas) e os logs do aplicativo com dados pessoais mascarados.\r\n"
            "Não inclui o .env, conversas, notas nem a base de conhecimento.\r\n"))
        zf.writestr("ambiente.txt", scrub(report))
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "configuracoes.json"
            export_settings(settings, cfg)
            zf.writestr("configuracoes.json", scrub(cfg.read_text(encoding="utf-8")))
        for name in LOG_NAMES:
            path = log_dir / name
            if not path.is_file():
                continue
            with path.open("rb") as fh:  # só o final de logs muito grandes
                size = path.stat().st_size
                if size > MAX_LOG_BYTES:
                    fh.seek(size - MAX_LOG_BYTES)
                data = fh.read().decode("utf-8", errors="replace")
            zf.writestr(f"logs/{name}.txt", scrub(data))
    return target
