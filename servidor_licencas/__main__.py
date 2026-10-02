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
    billing = None
    token = env.get("MERCADOPAGO_ACCESS_TOKEN", "").strip()
    if token:
        from servidor_licencas.billing import Billing, load_prices
        from servidor_licencas.mercadopago import MercadoPago

        prices_file = env.get("LICENCAS_ARQUIVO_PRECOS", "").strip()
        public_url = env.get("LICENCAS_URL_PUBLICA", "").strip()
        secret = env.get("MERCADOPAGO_WEBHOOK_SECRET", "").strip()
        if not (prices_file and public_url and secret):
            raise SystemExit("Com MERCADOPAGO_ACCESS_TOKEN defina também LICENCAS_ARQUIVO_PRECOS, "
                             "LICENCAS_URL_PUBLICA e MERCADOPAGO_WEBHOOK_SECRET.")
        store = Store(env.get("LICENCAS_BANCO", "licencas.db"))
        billing = Billing(store, MercadoPago(token, secret), load_prices(prices_file), public_url,
                          env.get("LICENCAS_URL_SITE", "").strip())
    else:
        store = Store(env.get("LICENCAS_BANCO", "licencas.db"))
    site = env.get("LICENCAS_PASTA_SITE", "").strip() or str(ROOT / "site")
    return create_app(store, key, env.get("LICENCAS_TOKEN_ADMIN", "").strip(), billing=billing,
                      site_dir=site, manual_dir=ROOT / "docs" / "manual")


def main() -> int:
    import uvicorn

    uvicorn.run(build_from_env(), host=os.environ.get("LICENCAS_HOST", "127.0.0.1"),
                port=int(os.environ.get("LICENCAS_PORTA", "8080")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
