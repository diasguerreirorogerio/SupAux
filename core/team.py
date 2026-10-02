"""Uso em equipe pela pasta compartilhada (Configurações → IA / RAG → Pasta da equipe).

Estrutura da pasta (ex.: `\\\\servidor\\SupAux`), tudo opcional:

    base\\                 documentos da base de conhecimento (equipe:)
    consultas\\  modelos\\  roteiros\\   glossario.txt  atalhos.txt
    notas\\<cliente>\\<analista>.md    notas de clientes (um arquivo por analista)
    auditoria\\<analista>_<computador>.jsonl   consultas executadas no banco
    caixa\\<analista>\\               atendimentos/lembretes enviados por colegas
    versao.txt            versão publicada pela TI (aviso de atualização)
    configuracao_padrao.json  configurações da empresa (Configurações → Exportar…)

Cada analista grava só nos próprios arquivos: duas pessoas nunca escrevem no mesmo
arquivo ao mesmo tempo, o que evita conflito em pasta de rede.
"""
from __future__ import annotations

import getpass
import hashlib
import os
import re
import socket
import unicodedata
from pathlib import Path

VERSION_FILE = "versao.txt"
DEFAULTS_FILE = "configuracao_padrao.json"
ENV_TEAM_FOLDER = "SUPAUX_EQUIPE"


def _slug(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9._-]+", "_", ascii_text).strip("._-").lower()


def user_name() -> str:
    """Quem está usando: SUPAUX_USUARIO (se definido) ou o usuário do Windows."""
    raw = os.environ.get("SUPAUX_USUARIO", "").strip()
    if not raw:
        try:
            raw = getpass.getuser()
        except Exception:  # noqa: BLE001 - sem usuário no ambiente
            raw = ""
    return _slug(raw) or "analista"


def machine_name() -> str:
    try:
        return _slug(socket.gethostname()) or "computador"
    except OSError:
        return "computador"


def audit_file(team_dir: Path) -> Path:
    return Path(team_dir) / "auditoria" / f"{user_name()}_{machine_name()}.jsonl"


def _version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text)[:3])


def newer_version(team_dir: Path | None, current: str) -> str:
    """Aviso quando a TI publicou uma versão mais nova em `versao.txt` ('' se não houver).

    Formato do arquivo: 1ª linha a versão (ex.: 0.37.0); as demais, a mensagem para a
    equipe (onde baixar, o que muda…)."""
    if team_dir is None:
        return ""
    try:
        lines = (Path(team_dir) / VERSION_FILE).read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError):
        return ""
    if not lines or not _version_tuple(lines[0]):
        return ""
    published = lines[0].strip()
    if _version_tuple(published) <= _version_tuple(current):
        return ""
    message = "\n".join(line for line in lines[1:]).strip()
    return (f"🆕 **Versão {published} do SupAux disponível** (você usa a {current})."
            + (f"\n\n{message}" if message else
               " Peça a atualização ao responsável ou rode o instalador da pasta da equipe."))


def bootstrap(settings, env=None):
    """Prepara o computador para a equipe ao iniciar. Devolve (configurações, aviso).

    1. Sem pasta da equipe nas Configurações, usa `SUPAUX_EQUIPE` do `.env` (gravado pelo
       instalador: `instalar.bat /equipe \\\\servidor\\SupAux`).
    2. Se a pasta tiver `configuracao_padrao.json` (exportado em Configurações →
       Exportar…), aplica-o na primeira vez e sempre que a TI o alterar. Preferências
       pessoais (tema, atalhos, fonte…) nunca são tocadas, e senhas não passam por ele.
    """
    from core.config import import_settings

    env = os.environ if env is None else env
    notes: list[str] = []
    if not settings.team_folder.strip() and env.get(ENV_TEAM_FOLDER, "").strip():
        settings.team_folder = env[ENV_TEAM_FOLDER].strip()
        notes.append(f"👥 Pasta da equipe configurada: `{settings.team_folder}`.")
    folder = settings.team_folder.strip()
    if folder:
        path = Path(folder) / DEFAULTS_FILE
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
        except OSError:
            digest = ""
        if digest and digest != settings.team_defaults_hash:
            try:
                updated, changed = import_settings(path, settings)
            except ValueError as exc:
                notes.append(f"⚠ `{DEFAULTS_FILE}` da equipe não foi aplicado: {exc}.")
            else:
                updated.team_defaults_hash = digest
                if not updated.team_folder.strip():
                    updated.team_folder = folder
                settings = updated
                names = ", ".join(changed[:6]) + ("…" if len(changed) > 6 else "")
                notes.append("⚙ Configurações padrão da equipe aplicadas"
                             + (f" ({len(changed)} item(ns): {names})." if changed
                                else " (nada mudou)."))
    return settings, "\n\n".join(notes)


def status_report(settings, app_version: str) -> str:
    """`/equipe`: como este computador está ligado à equipe."""
    folder = settings.team_folder.strip()
    lines = ["## 👥 Uso em equipe", "", f"- **Analista:** `{user_name()}` "
             f"(computador `{machine_name()}`)"]
    if not folder:
        lines += ["- **Pasta da equipe:** não configurada. Configure em Configurações → "
                  "IA / RAG → *Pasta da equipe* (ou peça à TI para reinstalar com `instalar.bat /equipe <pasta>`).",
                  "", "Sem a pasta, notas, consultas e modelos ficam só neste computador."]
        return "\n".join(lines)
    base = Path(folder)
    try:
        reachable = base.is_dir()
    except OSError:
        reachable = False
    lines.append(f"- **Pasta da equipe:** `{folder}` "
                 + ("✅ acessível" if reachable else "⚠ inacessível agora"))
    if reachable:
        def count(sub: str, pattern: str) -> int:
            try:
                return sum(1 for _ in (base / sub).glob(pattern))
            except OSError:
                return 0
        lines += [
            f"- **Compartilhado:** {count('base', '**/*.*')} documento(s) na base, "
            f"{count('consultas', '*.sql')} consulta(s), {count('modelos', '*.md')} "
            f"modelo(s), {count('roteiros', '*.md')} roteiro(s), "
            f"{count('notas', '*/')} cliente(s) com notas",
            f"- **Auditoria:** `{audit_file(base).relative_to(base)}`",
        ]
        defaults = base / DEFAULTS_FILE
        lines.append("- **Configuração padrão:** "
                     + ("aplicada" if settings.team_defaults_hash else "ainda não aplicada")
                     + f" (`{DEFAULTS_FILE}`)" if defaults.exists()
                     else f"- **Configuração padrão:** nenhuma (`{DEFAULTS_FILE}` não existe)")
        lines.append("- **Retenção dos dados da equipe:** "
                     + (f"{settings.team_retention_days} dias" if settings.team_retention_days
                        else "sem limite (defina em Configurações → Geral)"))
        newer = newer_version(base, app_version)
        lines.append(f"- **Versão:** {app_version}"
                     + (" — há versão nova (veja o aviso ao abrir)" if newer else " (atual)"))
    return "\n".join(lines)


def purge_own(team_dir: Path | None, days: int, now=None) -> dict[str, int]:
    """Retenção (LGPD) dos dados que ESTE analista gravou na pasta da equipe.

    Apaga da própria auditoria as consultas com mais de `days` dias e os itens já lidos
    da própria caixa de entrada. Notas de clientes e os arquivos dos colegas ficam
    como estão. `days = 0` não apaga nada."""
    from datetime import datetime, timedelta

    from core import handoff
    from core.query_log import purge_file

    result = {"auditoria": 0, "caixa": 0}
    if team_dir is None or days <= 0:
        return result
    now = now or datetime.now()
    result["auditoria"] = purge_file(audit_file(Path(team_dir)), days, now)
    limit = now - timedelta(days=days)
    try:
        read_dir = Path(team_dir) / handoff.INBOX / user_name() / handoff.READ_DIR
        for path in read_dir.glob("*.json"):
            try:
                sent = datetime.strptime(path.name[:15], "%Y%m%d_%H%M%S")
            except ValueError:
                sent = datetime.fromtimestamp(path.stat().st_mtime)
            if sent < limit:
                path.unlink()
                result["caixa"] += 1
    except OSError:
        pass
    return result
