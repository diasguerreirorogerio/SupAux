"""Duplo clique no Windows: inicia o SupAux sem janela de console.

Arquivos .pyw abrem com o Python do sistema, que não tem as dependências do
projeto. Se existir o ambiente virtual criado pelo instalar.bat (.venv), o app
é reaberto com o pythonw dele.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_PYTHON = ROOT / ".venv" / ("Scripts/pythonw.exe" if os.name == "nt" else "bin/python")

if (VENV_PYTHON.exists() and not os.environ.get("SUPAUX_IN_VENV")
        and Path(sys.executable).resolve() != VENV_PYTHON.resolve()):
    subprocess.Popen([str(VENV_PYTHON), str(Path(__file__).resolve())], cwd=ROOT,
                     env={**os.environ, "SUPAUX_IN_VENV": "1"})
    sys.exit(0)

sys.path.insert(0, str(ROOT))
from main import main  # noqa: E402

sys.exit(main())
