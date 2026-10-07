"""Servidor de licenças.

    python -m servidor_licencas                         sobe o servidor (variáveis de ambiente, veja o README)
    python -m servidor_licencas backup [pasta] [--manter N]     copia o banco com o servidor no ar
    python -m servidor_licencas restaurar <arquivo> [--forcar]  volta o banco a partir de um backup
    python -m servidor_licencas publicar <SupAux-X.Y.Z-windows.zip> [--notas "..."]  publica versão nova
"""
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
    key = _private_key(env)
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
                      site_dir=site, manual_dir=ROOT / "docs" / "manual", updates_dir=_updates_dir(env))


def _db_path(env) -> Path:
    return Path(env.get("LICENCAS_BANCO", "licencas.db"))


def _updates_dir(env) -> Path:
    """Versões publicadas: LICENCAS_PASTA_ATUALIZACOES ou atualizacoes/ ao lado do banco."""
    folder = env.get("LICENCAS_PASTA_ATUALIZACOES", "").strip()
    return Path(folder) if folder else _db_path(env).parent / "atualizacoes"


def _private_key(env) -> str:
    key = env.get("LICENCAS_CHAVE_PRIVADA", "").strip()
    key_file = env.get("LICENCAS_ARQUIVO_CHAVE_PRIVADA", "").strip()
    if not key and key_file:
        key = Path(key_file).read_text(encoding="utf-8").strip()
    return key


def run_publish(args: list[str], env=None) -> int:
    import argparse

    from servidor_licencas import updates

    env = os.environ if env is None else env
    parser = argparse.ArgumentParser(prog="python -m servidor_licencas publicar")
    parser.add_argument("arquivo", help="o .zip do build: SupAux-X.Y.Z-windows.zip")
    parser.add_argument("--notas", default="", help="o que mudou (aparece para o cliente)")
    parser.add_argument("--forcar", action="store_true", help="publica mesmo sendo versão mais antiga")
    opts = parser.parse_args(args)
    key = _private_key(env)
    if not key:
        print("ERRO: defina LICENCAS_CHAVE_PRIVADA (ou LICENCAS_ARQUIVO_CHAVE_PRIVADA): a versão é assinada.")
        return 1
    try:
        manifest = updates.publish(Path(opts.arquivo), _updates_dir(env), key, opts.notas, force=opts.forcar)
    except updates.PublishError as exc:
        print(f"ERRO: {exc}")
        return 1
    data = manifest["dados"]
    print(f"Publicada a versão {data['versao']} ({data['tamanho'] / 1024 / 1024:.0f} MB, "
          f"sha256 {data['sha256'][:16]}…). Os SupAux com servidor configurado vão avisar e oferecer a instalação.")
    return 0


def run_backup(args: list[str], env=None) -> int:
    import argparse

    from servidor_licencas import backup

    env = os.environ if env is None else env
    parser = argparse.ArgumentParser(prog="python -m servidor_licencas backup")
    parser.add_argument("pasta", nargs="?", default=None, help="onde guardar (padrão: backups/ ao lado do banco)")
    parser.add_argument("--manter", type=int, default=backup.DEFAULT_KEEP, help="quantas cópias guardar")
    opts = parser.parse_args(args)
    db = _db_path(env)
    folder = Path(opts.pasta) if opts.pasta else db.parent / "backups"
    try:
        target = backup.backup_database(db, folder, opts.manter)
    except backup.BackupError as exc:
        print(f"ERRO: {exc}")
        return 1
    print(f"Backup gravado: {target} ({len(backup.list_backups(folder))} cópia(s) guardada(s))")
    return 0


def run_restore(args: list[str], env=None) -> int:
    import argparse

    from servidor_licencas import backup

    env = os.environ if env is None else env
    parser = argparse.ArgumentParser(prog="python -m servidor_licencas restaurar")
    parser.add_argument("arquivo", help="backup a restaurar")
    parser.add_argument("--forcar", action="store_true", help="substitui o banco existente (guarda o atual antes)")
    opts = parser.parse_args(args)
    try:
        safety = backup.restore_database(Path(opts.arquivo), _db_path(env), force=opts.forcar)
    except backup.BackupError as exc:
        print(f"ERRO: {exc}")
        return 1
    print(f"Banco restaurado em {_db_path(env)}."
          + (f" O banco anterior ficou em {safety}." if safety else "") + " Reinicie o servidor.")
    return 0


def server_options(env=None) -> dict:
    """Endereço, porta e confiança no proxy.

    Atrás do Caddy (outro container), o servidor só vê o endereço do proxy; o do cliente de verdade vem no
    cabeçalho X-Forwarded-For, e só vale se o proxy for confiável. Sem isso, os limites por endereço (testes
    por dia, tentativas de entrada) viram limites GLOBAIS: dez pedidos de qualquer pessoa bloqueiam todos.
    LICENCAS_PROXY_CONFIAVEL=* só é seguro se a porta do servidor NÃO for publicada (o Compose já faz isso)."""
    env = os.environ if env is None else env
    return {"host": env.get("LICENCAS_HOST", "127.0.0.1"), "port": int(env.get("LICENCAS_PORTA", "8080")),
            "proxy_headers": True, "forwarded_allow_ips": env.get("LICENCAS_PROXY_CONFIAVEL", "127.0.0.1")}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "backup":
        return run_backup(argv[1:])
    if argv and argv[0] == "restaurar":
        return run_restore(argv[1:])
    if argv and argv[0] == "publicar":
        return run_publish(argv[1:])
    if argv:
        print("Uso: python -m servidor_licencas [backup [pasta] | restaurar <arquivo> | publicar <zip>]")
        return 2
    import uvicorn

    uvicorn.run(build_from_env(), **server_options(os.environ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
