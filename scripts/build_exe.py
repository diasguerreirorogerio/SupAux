"""Gera o executável do SupAux com PyInstaller.

Uso (na raiz do projeto, com o venv ativo):
    pip install pyinstaller
    python scripts/build_exe.py

Sem Windows à mão? A rotina .github/workflows/build-exe.yml faz tudo isso no GitHub
(Actions > "Gerar executável (Windows)") e testa o programa com `SupAux.exe --selftest`.

Resultado: dist/SupAux/SupAux.exe (Windows) — distribua a pasta dist/SupAux
inteira. Ao lado do executável ficam o .env (copie de .env.example) e a pasta
data/knowledge_base com os documentos; o índice é criado em data/index.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist" / "SupAux"
ICON = ROOT / "build" / "supaux.ico"


def make_icon() -> Path:
    """Desenha o ícone com o mesmo código do app (gui/theme.py) e salva em .ico."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(ROOT))
    from PyQt6.QtGui import QGuiApplication

    from gui.theme import create_app_icon

    _app = QGuiApplication.instance() or QGuiApplication([])  # QPixmap exige uma QGuiApplication
    ICON.parent.mkdir(parents=True, exist_ok=True)
    ok = create_app_icon().pixmap(256, 256).save(str(ICON), "ICO")
    del _app
    if not ok:
        raise SystemExit("Falha ao gerar o ícone .ico")
    return ICON


LICENSE_KEY_FILE = ROOT / "core" / "license_key.py"


def embed_public_key(public_key: str, server_url: str = "") -> str:
    """Grava a chave pública (e o servidor) de licenças no código a empacotar; devolve o original.

    Sem chave (SUPAUX_PUBLIC_KEY vazia) o build é livre: nenhuma licença é exigida."""
    original = LICENSE_KEY_FILE.read_text(encoding="utf-8")
    if public_key:
        LICENSE_KEY_FILE.write_text(
            '"""Chave pública de licenças (gravada pelo build comercial)."""\n'
            f'PUBLIC_KEY = "{public_key}"\nSERVER_URL = "{server_url}"\n', encoding="utf-8")
    return original


def main() -> None:
    original_key = embed_public_key(os.environ.get("SUPAUX_PUBLIC_KEY", "").strip(),
                                    os.environ.get("SUPAUX_LICENSE_SERVER", "").strip())
    print("Build COMERCIAL: licença exigida." if os.environ.get("SUPAUX_PUBLIC_KEY", "").strip()
          else "Build livre: nenhuma licença exigida.")
    try:
        build()
    finally:
        LICENSE_KEY_FILE.write_text(original_key, encoding="utf-8")  # não suja o repositório


def build() -> None:
    icon = make_icon()
    hidden = [
        "tiktoken_ext", "tiktoken_ext.openai_public",  # tokenizer usado pelos embeddings
        "pynput.keyboard._win32", "pynput.mouse._win32",
        "pynput.keyboard._xorg", "pynput.mouse._xorg",
        "PyQt6.QtMultimedia",  # gravação da tela (importado só quando o analista grava)
    ]
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--name", "SupAux", "--windowed", "--icon", str(icon),
        "--distpath", str(ROOT / "dist"), "--workpath", str(ROOT / "build" / "pyinstaller"),
        "--specpath", str(ROOT / "build"),
        # Dependências opcionais pesadas que o app não usa
        "--exclude-module", "torch", "--exclude-module", "tensorflow",
        "--exclude-module", "matplotlib", "--exclude-module", "IPython",
        # Novidades da versão (/novidades): lidas de dentro do pacote
        "--add-data", f"{ROOT / 'CHANGELOG.md'}{os.pathsep}.",
    ]
    for module in hidden:
        cmd += ["--hidden-import", module]
    # Módulos carregados por nome em tempo de execução (o PyInstaller não os enxerga):
    # os dialetos do sqlglot (validação do SQL somente leitura) e o driver do PostgreSQL
    for package in ("sqlglot", "psycopg", "psycopg_binary", "cryptography"):
        cmd += ["--collect-submodules", package]
    cmd.append(str(ROOT / "main.py"))
    print(" ".join(cmd))
    subprocess.run(cmd, check=True, cwd=ROOT)

    # Arquivos editáveis pelo usuário ficam FORA do pacote, ao lado do executável
    shutil.copy2(ROOT / ".env.example", DIST / ".env.example")
    kb = DIST / "data" / "knowledge_base"
    kb.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "data" / "knowledge_base" / "exemplos", kb / "exemplos",
                    dirs_exist_ok=True)
    for folder in ("consultas", "modelos", "roteiros", "exemplos_chamado"):
        shutil.copytree(ROOT / "data" / folder, DIST / "data" / folder, dirs_exist_ok=True)
    shutil.copytree(ROOT / "docs" / "manual", DIST / "docs" / "manual", dirs_exist_ok=True)
    print(f"\nPronto: {DIST}")


if __name__ == "__main__":
    main()
