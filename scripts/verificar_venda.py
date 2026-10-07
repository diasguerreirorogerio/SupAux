"""Confere se tudo está pronto para vender o SupAux (chaves, servidor, pagamento, preços, site, termos e privacidade).

    python scripts/verificar_venda.py                       # confere as variáveis do servidor
    python scripts/verificar_venda.py --servidor https://licencas.exemplo.com.br

Lê as mesmas variáveis do servidor de licenças (LICENCAS_CHAVE_PRIVADA ou
LICENCAS_ARQUIVO_CHAVE_PRIVADA, LICENCAS_TOKEN_ADMIN, MERCADOPAGO_*, LICENCAS_URL_PUBLICA,
LICENCAS_ARQUIVO_PRECOS) e, para conferir a chave pública do build, SUPAUX_PUBLIC_KEY (o valor da
variável SUPAUX_LICENSE_PUBLIC_KEY do GitHub) e SUPAUX_LICENSE_SERVER. Não grava nada e não manda
nenhum pagamento. Sai com 1 se houver FALHA; AVISO não reprova.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SITE_DIR = ROOT / "site"
LEGAL_DIR = ROOT / "docs" / "legal"

from core import license as licensing  # noqa: E402

OK, WARN, FAIL = "ok", "AVISO", "FALHA"


def _read_private(env) -> tuple[str, str]:
    key = env.get("LICENCAS_CHAVE_PRIVADA", "").strip()
    if key:
        return key, ""
    path = env.get("LICENCAS_ARQUIVO_CHAVE_PRIVADA", "").strip()
    if not path:
        return "", "defina LICENCAS_CHAVE_PRIVADA ou LICENCAS_ARQUIVO_CHAVE_PRIVADA"
    try:
        return Path(path).read_text(encoding="utf-8").strip(), ""
    except OSError as exc:
        return "", f"não consegui ler {path}: {exc}"


def check_keys(env) -> list[tuple[str, str, str]]:
    results = []
    private, problem = _read_private(env)
    if not private:
        return [(FAIL, "chave privada", problem)]
    try:
        derived = licensing.public_from_private(private)
    except ValueError as exc:
        return [(FAIL, "chave privada", str(exc))]
    results.append((OK, "chave privada", "válida"))
    from core.license_key import PUBLIC_KEY as embedded

    build_key = env.get("SUPAUX_PUBLIC_KEY", "").strip() or embedded
    if not build_key:
        results.append((FAIL, "chave pública do build",
                        "vazia: o .exe sairia livre (sem exigir licença). Ponha a chave pública "
                        f"na variável SUPAUX_LICENSE_PUBLIC_KEY do GitHub: {derived}"))
    elif build_key != derived:
        results.append((FAIL, "chave pública do build",
                        "NÃO combina com a chave privada do servidor: nenhuma licença emitida valeria "
                        f"no .exe. A pública correta é: {derived}"))
    else:
        results.append((OK, "chave pública do build", "combina com a privada"))
    server_url = env.get("SUPAUX_LICENSE_SERVER", "").strip()
    if not server_url:
        results.append((WARN, "endereço do servidor no build",
                        "SUPAUX_LICENSE_SERVER vazio: os clientes só ativariam por arquivo"))
    elif not server_url.startswith("https://"):
        results.append((FAIL, "endereço do servidor no build", "precisa ser https://"))
    else:
        results.append((OK, "endereço do servidor no build", server_url))
    return results


def check_server_config(env) -> list[tuple[str, str, str]]:
    results = []
    token = env.get("LICENCAS_TOKEN_ADMIN", "").strip()
    if not token:
        results.append((FAIL, "token de administrador", "LICENCAS_TOKEN_ADMIN vazio: a administração fica desligada"))
    elif len(token) < 24:
        results.append((FAIL, "token de administrador", "curto demais (use 24 caracteres ou mais, aleatórios)"))
    else:
        results.append((OK, "token de administrador", "definido"))
    mp = env.get("MERCADOPAGO_ACCESS_TOKEN", "").strip()
    if not mp:
        results.append((FAIL, "Mercado Pago", "MERCADOPAGO_ACCESS_TOKEN vazio: o servidor sobe sem vendas"))
    elif mp.startswith("TEST-"):
        results.append((WARN, "Mercado Pago", "token de TESTE: serve para ensaiar, não recebe de verdade"))
    elif re.match(r"^APP_USR-", mp):
        results.append((OK, "Mercado Pago", "token de produção"))
    else:
        results.append((WARN, "Mercado Pago", "o token não tem o formato usual (APP_USR-… ou TEST-…)"))
    if not env.get("MERCADOPAGO_WEBHOOK_SECRET", "").strip():
        results.append((FAIL, "segredo do webhook", "MERCADOPAGO_WEBHOOK_SECRET vazio: todo aviso de pagamento seria recusado"))
    else:
        results.append((OK, "segredo do webhook", "definido"))
    url = env.get("LICENCAS_URL_PUBLICA", "").strip()
    if not url:
        results.append((FAIL, "endereço público", "LICENCAS_URL_PUBLICA vazio"))
    elif not url.startswith("https://") or re.search(r"//(localhost|127\.|0\.0\.0\.0)", url):
        results.append((FAIL, "endereço público", "precisa ser https:// e alcançável pela internet "
                        "(o Mercado Pago não chega em localhost)"))
    else:
        results.append((OK, "endereço público", f"{url}  (webhook: {url.rstrip('/')}/webhooks/mercadopago)"))
    return results


def check_prices(env) -> list[tuple[str, str, str]]:
    from servidor_licencas.billing import load_prices

    path = env.get("LICENCAS_ARQUIVO_PRECOS", "").strip()
    if not path:
        return [(FAIL, "preços", "LICENCAS_ARQUIVO_PRECOS vazio (copie precos.exemplo.json para precos.json)")]
    try:
        prices = load_prices(path)
        example = load_prices(ROOT / "servidor_licencas" / "precos.exemplo.json")
    except (OSError, ValueError) as exc:
        return [(FAIL, "preços", str(exc))]
    if prices == example:
        return [(FAIL, "preços", "são os valores de EXEMPLO (R$ 1,00): ponha os seus")]
    summary = "; ".join(f"{plan}: " + ", ".join(f"{p} R$ {c / 100:.2f}" for p, c in periods.items())
                        for plan, periods in prices.items())
    return [(OK, "preços", summary + " (por analista)")]


def check_site(site_dir: Path = SITE_DIR) -> list[tuple[str, str, str]]:
    js = (site_dir / "config.js").read_text(encoding="utf-8") if (site_dir / "config.js").exists() else ""
    results = []
    for key, label in (("downloadUrl", "endereço do download"), ("contato", "e-mail de contato")):
        match = re.search(rf'{key}:\s*"([^"]*)"', js)
        if match and match.group(1).strip():
            results.append((OK, label, match.group(1)))
        else:
            results.append((WARN, label, f"{key} vazio em site/config.js"))
    return results


PENDING = re.compile(r"\[DEFINIR|MODELO para revisão")


def check_legal(site_dir: Path | None = None, legal_dir: Path | None = None) -> list[tuple[str, str, str]]:
    """Termos de uso e Política de privacidade: sem pendências, com a empresa identificada e já gerados no site."""
    site_dir, legal_dir = Path(site_dir or SITE_DIR), Path(legal_dir or LEGAL_DIR)
    results = []
    for name, label in (("termos", "termos de uso"), ("privacidade", "política de privacidade")):
        source = legal_dir / f"{name}.md"
        if not source.is_file():
            results.append((FAIL, label, f"arquivo ausente: {source}"))
            continue
        pending = len(PENDING.findall(source.read_text(encoding="utf-8")))
        page = site_dir / name / "index.html"
        page_html = page.read_text(encoding="utf-8") if page.is_file() else ""
        if pending:
            results.append((FAIL, label, f"{pending} pendência(s) em docs/legal/{name}.md "
                            "([DEFINIR: …] e o aviso de modelo): revise com o advogado e apague"))
        elif 'class="definir"' in page_html or not page_html:
            results.append((FAIL, label, f"o site está desatualizado em relação a docs/legal/{name}.md: "
                            "rode python scripts/gerar_site.py"))
        else:
            results.append((OK, label, "revisado e publicado no site"))
    js = (site_dir / "config.js").read_text(encoding="utf-8") if (site_dir / "config.js").exists() else ""
    missing = [key for key in ("razaoSocial", "cnpj", "encarregado")
               if not re.search(rf'{key}:\s*"[^"]+"', js)]
    results.append((FAIL, "identificação da empresa", "faltam em site/config.js (empresa): " + ", ".join(missing))
                   if missing else (OK, "identificação da empresa", "razão social, CNPJ e encarregado preenchidos"))
    return results


def _get(url: str, timeout: float = 10.0) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except (urllib.error.URLError, OSError) as exc:
        return 0, str(exc)


def check_live(url: str) -> list[tuple[str, str, str]]:
    url = url.rstrip("/")
    if not url.startswith("https://"):
        return [(FAIL, "servidor no ar", "use o endereço https:// público")]
    results = []
    status, body = _get(url + "/saude")
    results.append((OK, "servidor no ar", "/saude respondeu") if status == 200 and '"ok"' in body
                   else (FAIL, "servidor no ar", f"/saude não respondeu como esperado ({status or body})"))
    status, body = _get(url + "/v1/planos")
    if status == 200:
        try:
            ok = bool(json.loads(body).get("planos"))
        except ValueError:
            ok = False
        results.append((OK, "planos publicados", "/v1/planos lista os planos") if ok
                       else (FAIL, "planos publicados", "/v1/planos sem planos"))
    elif status == 503:
        results.append((FAIL, "planos publicados", "vendas desativadas no servidor (falta configurar o pagamento)"))
    else:
        results.append((FAIL, "planos publicados", f"/v1/planos respondeu {status or body}"))
    status, _ = _get(url + "/")
    results.append((OK, "site", "a página inicial abre") if status == 200
                   else (WARN, "site", f"a página inicial respondeu {status}"))
    return results


def run(env, live: str = "", site_dir: Path | None = None,
        legal_dir: Path | None = None) -> list[tuple[str, str, str]]:
    site_dir = Path(site_dir or SITE_DIR)
    results = (check_keys(env) + check_server_config(env) + check_prices(env) + check_site(site_dir)
               + check_legal(site_dir, legal_dir))
    if live:
        results += check_live(live)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Confere se o SupAux está pronto para vender.")
    parser.add_argument("--servidor", default="", help="endereço https:// do servidor, para testar no ar")
    opts = parser.parse_args(argv)
    results = run(os.environ, opts.servidor)
    for state, name, detail in results:
        print(f"[{state:5}] {name}: {detail}")
    failures = sum(1 for state, _, _ in results if state == FAIL)
    warnings = sum(1 for state, _, _ in results if state == WARN)
    print(f"\n{failures} falha(s), {warnings} aviso(s).")
    print("Pronto para vender." if not failures else "Corrija as falhas antes de vender.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
