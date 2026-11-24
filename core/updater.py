"""Atualização automática do SupAux (programa instalado, .exe).

O servidor de licenças publica a versão nova (o .zip gerado pelo build) com um manifesto
assinado pela mesma chave Ed25519 das licenças: versão, nome do arquivo, SHA-256, tamanho
e notas. O SupAux:

1. consulta `/v1/atualizacao` e confere a assinatura com a chave pública embutida no
   programa (um manifesto adulterado, ou de outra chave, é recusado);
2. baixa o .zip e confere tamanho e SHA-256 contra o manifesto assinado (um arquivo
   trocado no caminho, ou corrompido, é recusado e apagado);
3. só então oferece "Instalar atualização e reiniciar": um script do PowerShell espera
   o SupAux fechar, guarda a versão atual (para voltar se algo der errado), copia a nova
   por cima — sem tocar em `data\\` (configurações, histórico, licença) nem no `.env` —
   e abre o SupAux de novo.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from core import license as licensing

log = logging.getLogger(__name__)

UPDATES_DIR = Path("data/atualizacoes")
READY_FILE = "pronta.json"
SCRIPT_FILE = "instalar_atualizacao.ps1"
KEEP = ("data", ".env")  # nunca substituídos pela atualização
_SAFE_NAME = re.compile(r"^SupAux-[0-9][0-9A-Za-z.\-]*-windows\.zip$")


class UpdateError(RuntimeError):
    pass


@dataclass(frozen=True)
class Update:
    version: str
    file: str
    sha256: str
    size: int
    notes: str = ""
    published: str = ""

    def describe(self) -> str:
        notes = f"\n\n{self.notes.strip()}" if self.notes.strip() else ""
        return f"**SupAux {self.version}** ({self.size / 1024 / 1024:.0f} MB){notes}"


def version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text or "")[:3])


def parse_manifest(payload: object, public_key: str) -> Update:
    """Confere a assinatura e os campos do manifesto. Levanta UpdateError se algo não bater."""
    try:
        data = licensing.verify(payload, public_key)
    except licensing.LicenseError as exc:
        raise UpdateError("o anúncio de versão nova não tem uma assinatura válida "
                          "(ignorado por segurança)") from exc
    if data.get("tipo") != "atualizacao":
        raise UpdateError("o arquivo assinado não é um anúncio de atualização")
    try:
        update = Update(str(data["versao"]), str(data["arquivo"]), str(data["sha256"]).lower(),
                        int(data["tamanho"]), str(data.get("notas", "")), str(data.get("publicada", "")))
    except (KeyError, TypeError, ValueError) as exc:
        raise UpdateError("anúncio de atualização incompleto") from exc
    if not _SAFE_NAME.match(update.file) or not re.fullmatch(r"[0-9a-f]{64}", update.sha256) \
            or update.size <= 0 or not version_tuple(update.version):
        raise UpdateError("anúncio de atualização com dados inválidos")
    return update


def check(url: str, public_key: str, current: str, timeout: float = 8.0) -> Update | None:
    """A versão publicada se for mais nova que `current`; None se já está em dia."""
    if not url or not public_key:
        raise UpdateError("atualização automática indisponível: este SupAux não tem servidor configurado")
    try:
        with urllib.request.urlopen(f"{url.rstrip('/')}/v1/atualizacao", timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None  # o fornecedor ainda não publicou nenhuma versão
        raise UpdateError(f"o servidor recusou a consulta (HTTP {exc.code})") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise UpdateError(f"não consegui falar com o servidor ({url})") from exc
    update = parse_manifest(payload, public_key)
    return update if version_tuple(update.version) > version_tuple(current) else None


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download(update: Update, url: str, folder: Path = UPDATES_DIR, timeout: float = 30.0) -> Path:
    """Baixa e confere (tamanho e SHA-256 do manifesto assinado). Arquivo ruim é apagado."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / update.file
    if target.exists() and target.stat().st_size == update.size and sha256_of(target) == update.sha256:
        return target  # já baixado e conferido
    partial = target.with_suffix(".zip.part")
    try:
        with urllib.request.urlopen(f"{url.rstrip('/')}/v1/atualizacao/{update.file}",
                                    timeout=timeout) as response, open(partial, "wb") as out:
            received = 0
            for block in iter(lambda: response.read(1024 * 256), b""):
                received += len(block)
                if received > update.size:
                    raise UpdateError("o arquivo baixado é maior que o anunciado")
                out.write(block)
    except (urllib.error.URLError, OSError) as exc:
        partial.unlink(missing_ok=True)
        raise UpdateError(f"o download falhou: {exc}") from exc
    except UpdateError:
        partial.unlink(missing_ok=True)
        raise
    if partial.stat().st_size != update.size or sha256_of(partial) != update.sha256:
        partial.unlink(missing_ok=True)
        raise UpdateError("o arquivo baixado não confere com o anunciado (SHA-256): descartado")
    partial.replace(target)
    return target


# ------------------------------ instalação ---------------------------------- #
INSTALL_SCRIPT = r'''# Gerado pelo SupAux: instala a atualização baixada e reabre o programa.
param([int]$ProcessId, [string]$Zip, [string]$Dir, [string]$Version)
$ErrorActionPreference = "Stop"
$updates = Join-Path $Dir "data\atualizacoes"
$log = Join-Path $updates "instalacao.log"
function Log($text) { Add-Content -Path $log -Value "$(Get-Date -Format s) $text" -Encoding UTF8 }
$keep = @(__KEEP__)
$backup = Join-Path $updates ("anterior-" + (Get-Date -Format yyyyMMdd-HHmmss))
$work = Join-Path $updates "extraindo"
try {
    Log "Atualizando para $Version"
    if ($ProcessId -gt 0) { Wait-Process -Id $ProcessId -Timeout 120 -ErrorAction SilentlyContinue }
    if (Test-Path $work) { Remove-Item $work -Recurse -Force }
    # Extração direta (sobrecarga de 2 argumentos): funciona no Windows PowerShell 5.1 (.NET Framework)
    # e no PowerShell 7. O Expand-Archive -Force usa a sobrecarga de 3 argumentos, ausente no 5.1.
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory($Zip, $work)
    $source = Join-Path $work "SupAux"
    if (-not (Test-Path (Join-Path $source "SupAux.exe"))) { throw "o pacote não tem SupAux\SupAux.exe" }
    New-Item -ItemType Directory -Path $backup -Force | Out-Null
    $moved = @()
    try {
        foreach ($item in Get-ChildItem -LiteralPath $source -Force) {
            if ($keep -contains $item.Name) { continue }
            $dest = Join-Path $Dir $item.Name
            if (Test-Path -LiteralPath $dest) {
                Move-Item -LiteralPath $dest -Destination (Join-Path $backup $item.Name) -Force
                $moved += $item.Name
            }
            Copy-Item -LiteralPath $item.FullName -Destination $dest -Recurse -Force
        }
    } catch {
        Log "Falhou ao copiar ($($_.Exception.Message)); voltando a versão anterior"
        foreach ($name in $moved) {
            $dest = Join-Path $Dir $name
            if (Test-Path -LiteralPath $dest) { Remove-Item -LiteralPath $dest -Recurse -Force }
            Move-Item -LiteralPath (Join-Path $backup $name) -Destination $dest -Force
        }
        throw
    }
    Remove-Item $work -Recurse -Force
    Remove-Item (Join-Path $updates "__READY__") -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $Zip -Force -ErrorAction SilentlyContinue
    # só a versão anterior mais recente fica guardada (cada uma ocupa o tamanho do programa)
    Get-ChildItem -LiteralPath $updates -Directory -Filter "anterior-*" |
        Where-Object { $_.FullName -ne $backup } | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Log "Instalada a versão $Version (anterior guardada em $backup)"
} catch {
    Log "ERRO: $($_.Exception.Message)"
} finally {
    $exe = Join-Path $Dir "SupAux.exe"
    if (Test-Path $exe) { Start-Process -FilePath $exe -WorkingDirectory $Dir }
}
'''


def install_script() -> str:
    keep = ", ".join(f'"{name}"' for name in KEEP)
    return INSTALL_SCRIPT.replace("__KEEP__", keep).replace("__READY__", READY_FILE)


def mark_ready(update: Update, zip_path: Path, folder: Path = UPDATES_DIR) -> Path:
    """Registra a atualização baixada e conferida (a bandeja passa a oferecer a instalação)."""
    folder = Path(folder)
    (folder / SCRIPT_FILE).write_text(install_script(), encoding="utf-8-sig")  # BOM: PowerShell 5 lê UTF-8
    ready = folder / READY_FILE
    ready.write_text(json.dumps({"versao": update.version, "arquivo": str(Path(zip_path).resolve()),
                                 "sha256": update.sha256}, ensure_ascii=False), encoding="utf-8")
    return ready


def ready_update(current: str, folder: Path = UPDATES_DIR) -> dict | None:
    """A atualização baixada pronta para instalar (conferida de novo: nada mudou no disco)."""
    try:
        info = json.loads((Path(folder) / READY_FILE).read_text(encoding="utf-8"))
        zip_path = Path(info["arquivo"])
        if version_tuple(info["versao"]) <= version_tuple(current):
            return None  # já instalada
        if not zip_path.is_file() or sha256_of(zip_path) != info["sha256"]:
            return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return info


def install_command(info: dict, install_dir: Path, pid: int, folder: Path = UPDATES_DIR) -> list[str]:
    """Linha de comando que roda o script de instalação (desacoplado do SupAux)."""
    return ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
            "-File", str((Path(folder) / SCRIPT_FILE).resolve()), "-ProcessId", str(pid),
            "-Zip", str(info["arquivo"]), "-Dir", str(Path(install_dir).resolve()),
            "-Version", str(info["versao"])]


def command(arg: str, url: str, public_key: str, current: str, frozen: bool,
            folder: Path = UPDATES_DIR) -> str:
    """`/atualizar`: procura, baixa e confere a versão nova."""
    try:
        update = check(url, public_key, current)
    except UpdateError as exc:
        return f"⚠ {exc}."
    if update is None:
        return f"✅ O SupAux está na versão mais recente ({current})."
    if not frozen:
        return (f"Há uma versão nova: {update.describe()}\n\nA instalação automática vale para o "
                "programa instalado (SupAux.exe); aqui, atualize pelo código-fonte.")
    try:
        zip_path = download(update, url, folder)
    except UpdateError as exc:
        return f"⚠ {exc}."
    mark_ready(update, zip_path, folder)
    return (f"⬇ Versão nova baixada e conferida (assinatura e SHA-256): {update.describe()}\n\n"
            "Para instalar, use **Instalar atualização e reiniciar** no menu da bandeja. O SupAux "
            "fecha, troca os arquivos (suas configurações, histórico e licença ficam como estão) "
            "e abre de novo.")


CHECKED_FILE = "verificada.txt"


def startup_notice(current: str, url: str, public_key: str, frozen: bool,
                   folder: Path = UPDATES_DIR, today: str | None = None) -> str:
    """Aviso de versão nova ao abrir (no máximo uma consulta por dia; falha de rede é silenciosa)."""
    from datetime import date

    if not (frozen and url and public_key):
        return ""
    folder = Path(folder)
    today = today or date.today().isoformat()
    marker = folder / CHECKED_FILE
    try:
        if marker.read_text(encoding="utf-8").strip() == today:
            return ""
    except OSError:
        pass
    try:
        update = check(url, public_key, current, timeout=5.0)
    except UpdateError as exc:
        log.info("Verificação de atualização: %s", exc)
        return ""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        marker.write_text(today, encoding="utf-8")
    except OSError:
        pass
    if update is None:
        return ""
    return (f"⬆ Há uma versão nova do SupAux: {update.describe()}\n\nDigite `/atualizar` para baixar "
            "(o arquivo é conferido pela assinatura antes de instalar).")


# ------------------- instalação pelo código-fonte (atualizar.bat) ------------------- #
SOURCE_VERSION_URL = "https://raw.githubusercontent.com/diasguerreirorogerio/SupAux/main/core/config.py"
SOURCE_CHECKED_FILE = "verificada_fonte.txt"


def latest_source_version(url: str = SOURCE_VERSION_URL, timeout: float = 5.0) -> str:
    """A versão da branch main no GitHub ('' se não deu para saber)."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            text = response.read(200_000).decode("utf-8", "replace")
    except (urllib.error.URLError, OSError, ValueError):
        return ""
    found = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', text)
    return found[1] if found and version_tuple(found[1]) else ""


def source_notice(current: str, install_dir: Path, frozen: bool, enabled: bool = True,
                  url: str = SOURCE_VERSION_URL, folder: Path = UPDATES_DIR, today: str | None = None) -> str:
    """Aviso de versão nova para quem instalou pelo código-fonte (uma consulta por dia, sem barulho)."""
    from datetime import date

    install_dir = Path(install_dir)
    if frozen or not enabled or not (install_dir / "atualizar.bat").exists() or (install_dir / ".git").exists():
        return ""  # .exe tem /atualizar; clone git atualiza com git pull
    folder = Path(folder)
    today = today or date.today().isoformat()
    marker = folder / SOURCE_CHECKED_FILE
    try:
        if marker.read_text(encoding="utf-8").strip() == today:
            return ""
    except OSError:
        pass
    latest = latest_source_version(url)
    if not latest:
        return ""  # sem rede: tenta de novo na próxima abertura
    try:
        folder.mkdir(parents=True, exist_ok=True)
        marker.write_text(today, encoding="utf-8")
    except OSError:
        pass
    if version_tuple(latest) <= version_tuple(current):
        return ""
    return (f"⬆ Há uma versão nova do SupAux: **{latest}** (você usa a {current}). Para atualizar, dê "
            "duplo clique em **atualizar.bat** na pasta do SupAux (ele fecha o programa sozinho). "
            "Suas configurações e dados ficam como estão. Veja o que muda com `/novidades` depois de atualizar.")
