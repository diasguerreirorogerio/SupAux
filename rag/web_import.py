"""Importa páginas web (wiki interna, base de conhecimento de fornecedor) para a base.

    /importar-url https://wiki.empresa/suporte/erro-1045
    /atualizar-web          -> baixa de novo todas as páginas já importadas

A página é salva em `<base>/web/<nome>.html` (com a URL de origem num comentário)
e entra na busca como qualquer outro documento. A lista fica em
`data/fontes_web.json`. Usa o proxy do sistema (variáveis HTTP(S)_PROXY).
"""
from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from core.export import slugify

log = logging.getLogger(__name__)

SOURCES_FILE = Path("data/fontes_web.json")
WEB_SUBDIR = "web"
MAX_BYTES = 5 * 1024 * 1024
TIMEOUT_S = 20
USER_AGENT = "SupAux/1.0 (assistente de suporte; importacao de documentacao)"


class ImportFailed(Exception):
    pass


def _validate(url: str) -> str:
    url = url.strip().strip("<>").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ImportFailed("use um endereço completo começando com http:// ou https://")
    return url


def fetch(url: str, opener=None) -> tuple[str, str]:
    """Baixa a página: (conteúdo, extensão '.html' ou '.txt')."""
    opener = opener or urllib.request.urlopen
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with opener(request, timeout=TIMEOUT_S) as response:
            ctype = response.headers.get("Content-Type", "")
            if not any(t in ctype for t in ("text/html", "text/plain", "application/xhtml")) and ctype:
                raise ImportFailed(f"o endereço não é uma página de texto ({ctype.split(';')[0]})")
            raw = response.read(MAX_BYTES + 1)
            charset = response.headers.get_content_charset() or "utf-8"
    except ImportFailed:
        raise
    except urllib.error.HTTPError as exc:
        hint = " (a página exige login? Salve-a pelo navegador e arraste o .html no chat)" \
            if exc.code in (401, 403) else ""
        raise ImportFailed(f"o servidor respondeu {exc.code} {exc.reason}{hint}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ImportFailed(f"não foi possível acessar o endereço: {reason}") from exc
    if len(raw) > MAX_BYTES:
        raise ImportFailed("página grande demais (mais de 5 MB)")
    try:
        text = raw.decode(charset, errors="replace")
    except LookupError:
        text = raw.decode("utf-8", errors="replace")
    return text, (".txt" if "text/plain" in ctype else ".html")


def _file_name(url: str, ext: str) -> str:
    parsed = urlparse(url)
    return slugify(f"{parsed.netloc} {parsed.path} {parsed.query}")[:60] + ext


def _load_sources(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_sources(sources: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sources, ensure_ascii=False, indent=1), encoding="utf-8")


def import_url(url: str, kb_dir: str | Path, sources_file: Path = SOURCES_FILE,
               opener=None) -> Path:
    url = _validate(url)
    content, ext = fetch(url, opener)
    if not re.search(r"\w", content):
        raise ImportFailed("a página veio vazia")
    folder = Path(kb_dir) / WEB_SUBDIR
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / _file_name(url, ext)
    stamp = f"{datetime.now():%d/%m/%Y %H:%M}"
    header = (f"<!-- fonte: {url} | importado em {stamp} -->\n" if ext == ".html"
              else f"Fonte: {url} (importado em {stamp})\n\n")
    target.write_text(header + content, encoding="utf-8")
    sources = _load_sources(sources_file)
    sources[url] = {"arquivo": target.name, "atualizado": stamp}
    _save_sources(sources, sources_file)
    return target


def refresh_all(kb_dir: str | Path, sources_file: Path = SOURCES_FILE,
                opener=None) -> tuple[list[str], list[str]]:
    """Baixa de novo todas as páginas importadas: (atualizadas, falhas com motivo)."""
    done, failed = [], []
    for url in list(_load_sources(sources_file)):
        try:
            import_url(url, kb_dir, sources_file, opener)
            done.append(url)
        except ImportFailed as exc:
            failed.append(f"{url}: {exc}")
    return done, failed


def sources_list(sources_file: Path = SOURCES_FILE) -> list[tuple[str, str]]:
    return [(url, info.get("atualizado", "")) for url, info in _load_sources(sources_file).items()]
