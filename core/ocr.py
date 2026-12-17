"""OCR local dos prints com o Tesseract (opcional), para o modo offline.

Sem IA, o SupAux não conseguia ler os prints colados no chat. Com o Tesseract instalado no computador,
ele extrai o texto do print (tudo localmente, nada sai da máquina) e busca esse texto na base de
conhecimento e nas conversas anteriores. Sem o Tesseract, segue como antes: avisa e pede o texto.

O programa é procurado no caminho de Configurações → Geral, no PATH e nas pastas de instalação
padrão do Windows. Não há dependência Python nova: o Tesseract roda como programa externo.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

log = logging.getLogger(__name__)

TIMEOUT = 40          # segundos por imagem
MAX_IMAGES = 4
MAX_TEXT = 2000       # caracteres guardados de cada leitura
MAX_QUERY = 400       # caracteres do texto lido que entram na busca
PREFERRED_LANGS = ("por", "eng")
DOWNLOAD_HINT = ("Para eu ler o texto dos prints sem IA, instale o Tesseract OCR (gratuito; no Windows, o "
                 "instalador da UB Mannheim, com o idioma português) e reabra o SupAux. Veja `/diagnostico`.")
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW: sem janela preta piscando


def _windows_candidates(env: dict | None = None) -> list[Path]:
    env = os.environ if env is None else env
    out = []
    for var, sub in (("ProgramFiles", "Tesseract-OCR"), ("ProgramFiles(x86)", "Tesseract-OCR"),
                     ("LOCALAPPDATA", r"Programs\Tesseract-OCR"), ("LOCALAPPDATA", "Tesseract-OCR")):
        base = env.get(var)
        if base:
            out.append(Path(base) / sub / "tesseract.exe")
    return out


def find_tesseract(configured: str = "", which=shutil.which, env: dict | None = None) -> str | None:
    """Caminho do executável do Tesseract, ou None se não estiver instalado."""
    configured = (configured or "").strip().strip('"')
    if configured:
        path = Path(configured)
        if path.is_dir():
            path = path / ("tesseract.exe" if sys.platform == "win32" else "tesseract")
        if path.is_file():
            return str(path)
    found = which("tesseract")
    if found:
        return found
    for path in _windows_candidates(env):
        if path.is_file():
            return str(path)
    return None


def _run(args: list[str], run=subprocess.run, timeout: int = TIMEOUT) -> subprocess.CompletedProcess:
    return run(args, capture_output=True, timeout=timeout, creationflags=_NO_WINDOW)


def version(exe: str, run=subprocess.run) -> str:
    try:
        done = _run([exe, "--version"], run, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    text = (done.stdout or b"").decode("utf-8", "replace") + (done.stderr or b"").decode("utf-8", "replace")
    match = re.search(r"tesseract\s+v?([\d.]+)", text, re.I)
    return match.group(1) if match else ""


def languages(exe: str, run=subprocess.run) -> list[str]:
    """Idiomas instalados que o SupAux usa (português e inglês), na ordem de preferência."""
    try:
        done = _run([exe, "--list-langs"], run, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    text = (done.stdout or b"").decode("utf-8", "replace")
    installed = {line.strip() for line in text.splitlines()[1:] if line.strip()}
    return [lang for lang in PREFERRED_LANGS if lang in installed]


def clean(text: str) -> str:
    """Junta as linhas lidas, sem linhas vazias nem lixo de um caractere só."""
    lines = []
    for line in text.replace("\f", "\n").splitlines():
        line = " ".join(line.split())
        if len(re.sub(r"\W", "", line)) >= 2:
            lines.append(line)
    return "\n".join(lines)[:MAX_TEXT]


def extract(image: bytes, exe: str, langs: list[str] | None = None, run=subprocess.run) -> str:
    """Texto de uma imagem (PNG/JPG). Devolve '' se não leu nada ou se o Tesseract falhou."""
    with tempfile.TemporaryDirectory(prefix="supaux-ocr-") as folder:
        path = Path(folder) / "print.png"
        path.write_bytes(image)
        args = [exe, str(path), "stdout"]
        if langs:
            args += ["-l", "+".join(langs)]
        try:
            done = _run(args, run)
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("OCR falhou: %s", exc)
            return ""
    if done.returncode != 0:
        log.warning("OCR falhou (código %s): %s", done.returncode,
                    (done.stderr or b"").decode("utf-8", "replace")[:200])
        return ""
    return clean((done.stdout or b"").decode("utf-8", "replace"))


def read_images(images: list[bytes], configured: str = "", run=subprocess.run,
                which=shutil.which) -> tuple[str, str]:
    """(texto lido de todas as imagens, problema). Problema '' quando o Tesseract rodou."""
    exe = find_tesseract(configured, which)
    if exe is None:
        return "", "missing"
    langs = languages(exe, run)
    texts = [extract(image, exe, langs, run) for image in images[:MAX_IMAGES]]
    return "\n".join(t for t in texts if t), ""


def query_from(text: str) -> str:
    """Trecho do texto lido que vai para a busca (mensagens de erro costumam estar no começo)."""
    return " ".join(text.split())[:MAX_QUERY]


def quoted(text: str, limit: int = 600) -> str:
    """Texto lido, em citação, para o analista conferir o que o OCR entendeu."""
    short = text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " …"
    return "\n".join("> " + line for line in short.splitlines())


def diagnostic(configured: str = "", run=subprocess.run, which=shutil.which) -> tuple[bool | None, str]:
    """Linha do /diagnostico: (True, ...) instalado; (None, ...) ausente (é opcional)."""
    exe = find_tesseract(configured, which)
    if exe is None:
        if configured.strip():
            return False, f"não encontrei o Tesseract em `{configured.strip()}` (Configurações → Geral)"
        return None, "Tesseract não instalado (opcional): sem IA, os prints não são lidos"
    names = {"por": "português", "eng": "inglês"}
    langs = languages(exe, run)
    ver = version(exe, run)
    if not langs:
        return True, (f"Tesseract {ver} encontrado, mas sem os idiomas português/inglês: a leitura pode sair "
                      "pior (instale o idioma português)").replace("  ", " ")
    return True, f"Tesseract {ver} encontrado ({', '.join(names[x] for x in langs)}): lê prints sem IA".replace(
        "Tesseract  ", "Tesseract ")


def check(settings) -> tuple[bool, str]:
    """Botão "Testar OCR" das Configurações: (ok, mensagem)."""
    ok, msg = diagnostic(getattr(settings, "ocr_tesseract_path", ""))
    return bool(ok), msg
