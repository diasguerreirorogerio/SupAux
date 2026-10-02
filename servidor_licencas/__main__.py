"""Sobe o servidor:  python -m servidor_licencas   (variáveis de ambiente, veja o README)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def build_from_env(env=None):
    from servidor_licencas.app import create_app
    from servidor_licencas.store import Store

    env = os.environ if env is None else env
    key = env.get("LICENCAS_CHAVE_PRIVADA", "").strip()
    key_file = env.get("LICENCAS_ARQUIVO_CHAVE_PRIVADA", "").strip()
    if not key and key_file:
        key = Path(key_file).read_text(encoding="utf-8").strip()
    if not key:
        raise SystemExit("Defina LICENCAS_CHAVE_PRIVADA (ou LICENCAS_ARQUIVO_CHAVE_PRIVADA).")
    return create_app(Store(env.get("LICENCAS_BANCO", "licencas.db")), key,
                      env.get("LICENCAS_TOKEN_ADMIN", "").strip())


def main() -> int:
    import uvicorn

    uvicorn.run(build_from_env(), host=os.environ.get("LICENCAS_HOST", "127.0.0.1"),
                port=int(os.environ.get("LICENCAS_PORTA", "8080")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
