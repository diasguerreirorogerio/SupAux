"""`/cnpj`: confere o dígito do CNPJ e consulta os dados públicos da empresa (situação cadastral, endereço).

    /cnpj 11.222.333/0001-81     dígito + consulta pública
    /cnpj Padaria Silva          o CNPJ anotado nas notas do cliente (`/nota Padaria Silva | cnpj: ...`)
    /cnpj 529.982.247-25         CPF: só o dígito, nunca é consultado em lugar nenhum

A consulta vai para a BrasilAPI (pública e gratuita) só quando o comando roda, levando apenas o
CNPJ. O endereço fica em Configurações → Fiscal; vazio desliga a consulta (fica só o dígito).
A resposta é guardada em `data/cache/cnpj/` por 7 dias, e sem internet o SupAux usa a última que
tiver, dizendo de quando é. Sócios não são mostrados.
"""
from __future__ import annotations

import json
import logging
import re
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from core import br_ids

log = logging.getLogger(__name__)

DEFAULT_URL = "https://brasilapi.com.br/api/cnpj/v1/{cnpj}"
CACHE_DIR = Path("data/cache/cnpj")
CACHE_DAYS = 7
TIMEOUT_S = 10
USAGE = ("Uso: `/cnpj 11.222.333/0001-81` (confere o dígito e consulta a situação cadastral), "
         "`/cnpj <cliente>` (o CNPJ anotado nas notas dele) ou `/cnpj <CPF>` (só o dígito).")
_CNPJ_IN_TEXT = re.compile(r"(?<![0-9A-Za-z])([0-9A-Za-z]{2}\.?[0-9A-Za-z]{3}\.?[0-9A-Za-z]{3}/?[0-9A-Za-z]{4}-?\d{2})(?![0-9A-Za-z])")


class CnpjLookupError(RuntimeError):
    """Consulta que não deu certo (mensagem pronta para o chat)."""


def _cache_file(cnpj: str, folder: Path) -> Path:
    return folder / f"{cnpj}.json"


def read_cache(cnpj: str, folder: Path = CACHE_DIR) -> tuple[dict, float] | None:
    try:
        payload = json.loads(_cache_file(cnpj, folder).read_text(encoding="utf-8"))
        return payload["dados"], float(payload["consultado"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write_cache(cnpj: str, data: dict, folder: Path = CACHE_DIR, now: float | None = None) -> None:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        payload = {"consultado": now or time.time(), "dados": data}
        _cache_file(cnpj, folder).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except OSError as exc:
        log.warning("Não foi possível guardar a consulta do CNPJ: %s", exc)


def fetch(cnpj: str, url_template: str, opener=None, timeout: float = TIMEOUT_S) -> dict:
    """GET na API pública. Só o CNPJ vai na consulta."""
    url = url_template.replace("{cnpj}", cnpj) if "{cnpj}" in url_template else url_template.rstrip("/") + "/" + cnpj
    request = urllib.request.Request(url, headers={"User-Agent": "SupAux", "Accept": "application/json"})
    open_url = opener or urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ssl.create_default_context())).open
    try:
        with open_url(request, timeout=timeout) as response:
            body = response.read(256 * 1024)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise CnpjLookupError("a Receita não tem esse CNPJ (o serviço respondeu que não encontrou)") from exc
        if exc.code == 429:
            raise CnpjLookupError("o serviço de consulta pediu para esperar (muitas consultas seguidas); "
                               "tente daqui a um minuto") from exc
        if exc.code == 400:
            raise CnpjLookupError("o serviço de consulta recusou esse CNPJ (o CNPJ alfanumérico pode ainda não "
                               "ser aceito por ele)") from exc
        raise CnpjLookupError(f"o serviço de consulta respondeu com erro {exc.code}") from exc
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise CnpjLookupError("sem resposta do serviço de consulta (sem internet ou serviço fora do ar)") from exc
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise CnpjLookupError("o serviço de consulta respondeu algo que não é JSON") from exc
    if not isinstance(data, dict) or not (data.get("razao_social") or data.get("nome")):
        raise CnpjLookupError("a resposta do serviço de consulta veio sem a razão social")
    return data


def _date(value) -> str:
    text = str(value or "")
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return text


def _yes_no(value) -> str:
    if value is None or value == "":
        return "não informado"
    return "sim" if value in (True, "true", "S", "Sim", "sim", 1) else "não"


def describe(data: dict, cnpj: str, consulted: float, cached: bool, stale: bool) -> str:
    name = data.get("razao_social") or data.get("nome") or "?"
    situation = str(data.get("descricao_situacao_cadastral") or data.get("situacao") or "não informada")
    active = situation.strip().upper() == "ATIVA"
    icon = "✅" if active else "⛔"
    lines = [f"🏢 **{name}** · CNPJ {br_ids.format_cnpj(cnpj)}", ""]
    since = _date(data.get("data_situacao_cadastral"))
    reason = data.get("descricao_motivo_situacao_cadastral") or data.get("motivo_situacao")
    sit_line = f"{icon} Situação cadastral: **{situation.title()}**" + (f" desde {since}" if since else "")
    if not active and reason and str(reason).upper() not in ("SEM MOTIVO", ""):
        sit_line += f" ({str(reason).capitalize()})"
    lines.append(sit_line + ".")
    rows = ["", "| | |", "|---|---|"]
    if data.get("nome_fantasia") or data.get("fantasia"):
        rows.append(f"| Nome fantasia | {data.get('nome_fantasia') or data.get('fantasia')} |")
    if data.get("data_inicio_atividade") or data.get("abertura"):
        rows.append(f"| Abertura | {_date(data.get('data_inicio_atividade') or data.get('abertura'))} |")
    cnae = data.get("cnae_fiscal")
    if cnae or data.get("cnae_fiscal_descricao"):
        rows.append(f"| Atividade principal | {cnae or ''} {data.get('cnae_fiscal_descricao') or ''} |".replace("|  ", "| "))
    if data.get("natureza_juridica"):
        rows.append(f"| Natureza jurídica | {data['natureza_juridica']} |")
    porte = data.get("descricao_porte") or data.get("porte")
    if porte:
        rows.append(f"| Porte | {porte} |")
    if "opcao_pelo_simples" in data or "opcao_pelo_mei" in data:
        rows.append(f"| Simples Nacional | {_yes_no(data.get('opcao_pelo_simples'))} · MEI {_yes_no(data.get('opcao_pelo_mei'))} |")
    street = " ".join(str(data.get(k) or "").strip() for k in ("descricao_tipo_de_logradouro", "logradouro")).strip()
    address = ", ".join(x for x in (street, str(data.get("numero") or "").strip(),
                                    str(data.get("complemento") or "").strip(),
                                    str(data.get("bairro") or "").strip()) if x)
    city = " / ".join(x for x in (str(data.get("municipio") or "").title(), str(data.get("uf") or "")) if x.strip())
    cep = br_ids.only_digits(data.get("cep"))
    if address or city:
        rows.append(f"| Endereço | {address}" + (f", {city}" if city else "")
                    + (f", CEP {cep[:5]}-{cep[5:]}" if len(cep) == 8 else "") + " |")
    if data.get("situacao_especial"):
        rows.append(f"| Situação especial | {data['situacao_especial']} |")
    lines += rows if len(rows) > 3 else []
    when = datetime.fromtimestamp(consulted).strftime("%d/%m/%Y %H:%M")
    if stale:
        lines += ["", f"*⚠ Sem resposta do serviço agora: estes dados são da consulta de {when}.*"]
    elif cached:
        lines += ["", f"*Consulta de {when} (guardada por {CACHE_DAYS} dias).*"]
    if data.get("opcao_pelo_simples") is not None:
        lines += ["", "*Simples ou não muda a tributação da nota: empresa do Simples usa CSOSN (CRT 1), "
                      "regime normal usa CST (rejeições 590 e 591).*"]
    return "\n".join(lines)


def find_in_notes(book, name: str) -> tuple[str, str]:
    """(título do cliente, CNPJ da nota mais recente que cita um CNPJ válido) ou ('', '')."""
    try:
        title, entries = book.load(name)
    except Exception:  # noqa: BLE001 - nota ilegível: sem CNPJ
        return "", ""
    for _, text in reversed(entries):
        for match in _CNPJ_IN_TEXT.finditer(str(text)):
            cnpj = br_ids.clean_cnpj(match.group(1))
            if br_ids.cnpj_valid(cnpj):
                return title or name, cnpj
    return (title or name, "") if entries else ("", "")


def command(arg: str, url_template: str = DEFAULT_URL, book=None, cache_dir: Path = CACHE_DIR,
            opener=None, now: float | None = None) -> str:
    arg = " ".join(arg.split())
    if not arg:
        return USAGE
    raw = br_ids.clean_cnpj(arg)
    client = ""
    if len(br_ids.only_digits(arg)) == 11 and len(raw) == 11:
        if br_ids.cpf_valid(raw):
            return (f"✅ CPF {br_ids.format_cpf(raw)}: o dígito confere. CPF não é consultado em lugar nenhum "
                    "(é dado pessoal); o SupAux só confere o dígito.")
        return f"⚠ CPF {br_ids.format_cpf(raw)}: o dígito verificador **não confere**. Peça o número de novo ao cliente."
    if len(raw) != 14 or not any(c.isdigit() for c in raw):
        if book is None:
            return USAGE
        client, raw = find_in_notes(book, arg)
        if not client:
            return f"Não achei um cliente chamado **{arg}** nem um CNPJ nesse texto.\n\n{USAGE}"
        if not raw:
            return (f"**{client}** não tem CNPJ anotado. Anote com `/nota {client} | cnpj: 11.222.333/0001-81` "
                    "e use `/cnpj` de novo.")
    if not br_ids.cnpj_valid(raw):
        right = br_ids.cnpj_check_digits(raw[:12]) if re.fullmatch(r"[0-9A-Z]{12}\d{2}", raw) else ""
        tail = f" Com essa raiz, o final certo seria **{right}**." if right else ""
        return (f"⚠ CNPJ {br_ids.format_cnpj(raw)}: o dígito verificador **não confere**.{tail} "
                "A SEFAZ rejeita a nota com esse CNPJ (207/208). Peça o número de novo ao cliente.")
    head = f"*CNPJ anotado nas notas de {client}.*\n\n" if client else ""
    if not url_template.strip():
        return (head + f"✅ CNPJ {br_ids.format_cnpj(raw)}: o dígito confere. A consulta da situação cadastral está "
                "desligada (Configurações → Fiscal → Consulta de CNPJ).")
    now = now or time.time()
    cached = read_cache(raw, cache_dir)
    if cached and now - cached[1] < CACHE_DAYS * 86400:
        return head + describe(cached[0], raw, cached[1], cached=True, stale=False)
    try:
        data = fetch(raw, url_template.strip(), opener=opener)
    except CnpjLookupError as exc:
        if cached:
            return head + describe(cached[0], raw, cached[1], cached=True, stale=True)
        return (head + f"✅ CNPJ {br_ids.format_cnpj(raw)}: o dígito confere, mas não consegui a situação "
                f"cadastral: {exc}.")
    write_cache(raw, data, cache_dir, now)
    return head + describe(data, raw, now, cached=False, stale=False)
