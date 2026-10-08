"""Atualiza uma instalação feita pelo código-fonte (instalar.bat) para a versão nova.

    atualizar.bat                         baixa a branch main do GitHub e instala
    atualizar.bat --zip SupAux-main.zip   usa um ZIP já baixado (sem internet)

O que faz:
1. pede ao SupAux aberto que feche (ou avisa, se não conseguir);
2. baixa/abre o ZIP e acha a pasta do programa dentro dele (o ZIP do GitHub vem com
   `SupAux-main\\` dentro: isso é tratado aqui, sem pasta sobrando);
3. guarda os arquivos atuais do programa em `data\\atualizacoes\\fonte-anterior-<data>\\`;
4. copia a versão nova por cima, SEM tocar em `.env`, `.venv`, `.git` e nos seus dados:
   em `data\\` só entram arquivos que ainda não existem (exemplos novos). As pastas do
   programa (core, gui…) são trocadas inteiras; arquivos soltos na raiz que a versão nova
   não traz ficam onde estão (podem ser seus);
5. atualiza as dependências (`pip install -r requirements.txt`).

Instalações com git (`.git` na pasta) devem usar `git pull` — o script avisa e para.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_URL = "https://github.com/diasguerreirorogerio/SupAux/archive/refs/heads/main.zip"
NEVER_TOUCH = {".env", ".venv", ".git", "data"}  # na raiz da instalação
SINGLE_INSTANCE_KEY = "SupAux-single-instance"   # o mesmo de main.py
_keep_app: list = []


class UpdateError(RuntimeError):
    pass


def read_version(folder: Path) -> str:
    try:
        text = (folder / "core" / "config.py").read_text(encoding="utf-8")
    except OSError:
        return "?"
    found = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', text)
    return found[1] if found else "?"


def version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text)[:3])


def find_program_root(extracted: Path) -> Path:
    """A pasta que tem main.py e core/ (direto no ZIP ou dentro de SupAux-main/)."""
    for candidate in [extracted, *sorted(p for p in extracted.iterdir() if p.is_dir())]:
        if (candidate / "main.py").is_file() and (candidate / "core" / "config.py").is_file():
            return candidate
    raise UpdateError("o ZIP não parece ser do SupAux (não achei main.py e core/config.py)")


def download(url: str, target: Path, timeout: float = 60.0) -> Path:
    print(f"Baixando {url} ...")
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response, open(target, "wb") as out:
            shutil.copyfileobj(response, out)
    except OSError as exc:
        raise UpdateError(f"não consegui baixar a versão nova: {exc}") from exc
    return target


def close_running_app(wait_s: float = 15.0) -> bool:
    """Pede ao SupAux aberto que feche. True se não ficou nenhum aberto."""
    try:
        from PyQt6.QtCore import QCoreApplication
        from PyQt6.QtNetwork import QLocalSocket
    except ImportError:
        return True
    if QCoreApplication.instance() is None:  # o QLocalSocket precisa de uma aplicação Qt
        _keep_app.append(QCoreApplication([]))

    def connect() -> QLocalSocket | None:
        socket = QLocalSocket()
        socket.connectToServer(SINGLE_INSTANCE_KEY)
        return socket if socket.waitForConnected(300) else None

    socket = connect()
    if socket is None:
        return True
    print("O SupAux está aberto: pedindo para ele fechar...")
    socket.write(b"quit")
    socket.waitForBytesWritten(500)
    socket.disconnectFromServer()
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        time.sleep(0.5)
        still = connect()
        if still is None:
            return True
        still.disconnectFromServer()
    return False


def apply(source: Path, install: Path, now: datetime | None = None) -> dict:
    """Copia a versão nova sobre a instalação. Devolve o que foi feito (para o resumo)."""
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    backup = install / "data" / "atualizacoes" / f"fonte-anterior-{stamp}"
    replaced, added_data, kept_data = 0, [], 0
    backup.mkdir(parents=True, exist_ok=True)
    for item in sorted(source.iterdir()):
        if item.name in NEVER_TOUCH:
            continue
        current = install / item.name
        if current.exists():  # guarda a versão atual antes de trocar
            shutil.move(str(current), str(backup / item.name))
        if item.is_dir():
            shutil.copytree(item, current)
        else:
            shutil.copy2(item, current)
        replaced += 1
    new_data = source / "data"
    if new_data.is_dir():  # dados: só o que ainda não existe (exemplos novos)
        for path in sorted(p for p in new_data.rglob("*") if p.is_file()):
            target = install / "data" / path.relative_to(new_data)
            if target.exists():
                kept_data += 1
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            added_data.append(str(target.relative_to(install)))
    return {"backup": backup, "replaced": replaced, "added_data": added_data, "kept_data": kept_data}


def install_dependencies(install: Path) -> None:
    print("Atualizando as dependências (pode levar alguns minutos)...")
    done = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r",
                           str(install / "requirements.txt")], cwd=install)
    if done.returncode != 0:
        raise UpdateError("a instalação das dependências falhou (veja as mensagens acima); "
                          "rode instalar.bat para tentar de novo")


def main(argv: list[str] | None = None, install: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(prog="atualizar.bat", description="Atualiza o SupAux instalado pelo código-fonte.")
    parser.add_argument("--zip", help="ZIP já baixado (em vez de baixar do GitHub)")
    parser.add_argument("--url", default=DEFAULT_URL, help="de onde baixar o ZIP")
    parser.add_argument("--forcar", action="store_true", help="instala mesmo se for a mesma versão ou mais antiga")
    parser.add_argument("--sem-dependencias", action="store_true", help="não roda o pip (uso em testes)")
    opts = parser.parse_args(argv)
    install = Path(install).resolve()
    if (install / ".git").exists():
        print("Esta pasta é um clone do git: atualize com `git pull origin main` e depois rode instalar.bat.")
        return 2
    current = read_version(install)
    try:
        with tempfile.TemporaryDirectory(prefix="supaux-atualizar-") as tmp:
            tmp = Path(tmp)
            archive = Path(opts.zip) if opts.zip else download(opts.url, tmp / "SupAux.zip")
            try:
                with zipfile.ZipFile(archive) as zf:
                    zf.extractall(tmp / "novo")
            except (OSError, zipfile.BadZipFile) as exc:
                raise UpdateError(f"o ZIP não abriu: {exc}") from exc
            source = find_program_root(tmp / "novo")
            new = read_version(source)
            print(f"Versão instalada: {current} · versão nova: {new}")
            if version_tuple(new) <= version_tuple(current) and not opts.forcar:
                print("Nada a fazer: esta já é a versão mais recente (use --forcar para reinstalar).")
                return 0
            if not close_running_app():
                raise UpdateError("o SupAux continua aberto; feche pelo menu da bandeja (Sair) e rode de novo")
            result = apply(source, install)
    except UpdateError as exc:
        print(f"ERRO: {exc}.")
        return 1
    print(f"Arquivos do programa atualizados ({result['replaced']} itens). "
          f"Versão anterior guardada em {result['backup']}.")
    if result["added_data"]:
        print(f"Exemplos novos em data\\: {', '.join(result['added_data'])}")
    print(f"Seus dados foram mantidos ({result['kept_data']} arquivo(s) de data\\ já existentes ficaram como estavam).")
    if not opts.sem_dependencias:
        try:
            install_dependencies(install)
        except UpdateError as exc:
            print(f"ERRO: {exc}.")
            return 1
    print(f"\nPronto: SupAux {new}. Abra pelo atalho da área de trabalho.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
