"""`/xml`: lê o XML de uma NF-e ou NFC-e e explica o que tem dentro, sem IA e sem internet.

    /xml C:\\notas\\52261212345678000195550010000012341000012345-procNFe.xml
    (ou arraste o arquivo .xml para a janela do chat)

Mostra emitente, destinatário, valores, impostos, pagamento, a chave de acesso (com o dígito
verificador conferido) e o protocolo da SEFAZ. Depois aponta o que costuma dar rejeição: soma dos
itens diferente do total, pagamento que não fecha, CNPJ/CPF ou GTIN com dígito errado, chave que
não bate com os dados da nota, ambiente de homologação, nota sem assinatura ou sem protocolo.

O arquivo só é lido: nada é enviado para a IA, para a SEFAZ ou para outro lugar.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from core import br_ids, nfe_key, sefaz_rejections

MAX_BYTES = 5 * 1024 * 1024
USAGE = ("Uso: `/xml <caminho do arquivo .xml>`, ou arraste o XML da NF-e ou da NFC-e para a janela do chat. "
         "O arquivo só é lido aqui: nada sai do computador.")

CRT = {"1": "Simples Nacional", "2": "Simples Nacional, excesso de sublimite", "3": "Regime Normal",
       "4": "Simples Nacional - MEI"}
PAYMENT = {
    "01": "Dinheiro", "02": "Cheque", "03": "Cartão de crédito", "04": "Cartão de débito",
    "05": "Crédito loja", "10": "Vale alimentação", "11": "Vale refeição", "12": "Vale presente",
    "13": "Vale combustível", "15": "Boleto", "16": "Depósito bancário", "17": "Pix",
    "18": "Transferência / carteira digital", "19": "Programa de fidelidade / cashback",
    "20": "Pix estático", "21": "Crédito em loja (devolução)", "22": "Pagamento eletrônico não informado",
    "90": "Sem pagamento", "99": "Outros",
}
PURPOSE = {"1": "normal", "2": "complementar", "3": "de ajuste", "4": "devolução de mercadoria"}
# códigos do protocolo que significam nota válida
AUTHORIZED = {"100": "Autorizado o uso", "150": "Autorizado o uso, fora de prazo"}
DENIED = {"110", "301", "302", "303"}
_MONEY_TOLERANCE = 0.01


@dataclass
class Finding:
    level: str  # "erro" (dá rejeição ou nota inválida) ou "atenção"
    text: str


@dataclass
class NfeInfo:
    model: str = ""
    number: str = ""
    series: str = ""
    issued: str = ""
    environment: str = ""
    emission_type: str = ""
    purpose: str = ""
    operation: str = ""
    uf_code: str = ""
    key: str = ""
    issuer: dict = field(default_factory=dict)
    recipient: dict = field(default_factory=dict)
    totals: dict = field(default_factory=dict)
    items: int = 0
    payments: list[tuple[str, float]] = field(default_factory=list)
    change: float = 0.0
    protocol: dict = field(default_factory=dict)
    signed: bool = False
    qr_code: bool = False
    findings: list[Finding] = field(default_factory=list)


class XmlProblem(ValueError):
    """XML que não dá para ler (mensagem pronta para o chat)."""


# ------------------------------------ leitura ------------------------------------ #
def _strip_namespaces(root: ET.Element) -> ET.Element:
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    return root


def load(text: str | bytes) -> ET.Element:
    data = text.encode("utf-8") if isinstance(text, str) else text
    head = data[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in data.lower():
        # XML fiscal não usa DOCTYPE; recusar evita arquivos montados para travar o leitor
        raise XmlProblem("o arquivo tem DOCTYPE/ENTITY, que XML fiscal não usa: não vou abrir")
    try:
        return _strip_namespaces(ET.fromstring(data))
    except ET.ParseError as exc:
        raise XmlProblem(f"XML mal formado ({exc}). Costuma ser arquivo cortado, editado à mão ou salvo "
                         "com outra codificação (o certo é UTF-8)") from exc


def _text(el: ET.Element | None, path: str, default: str = "") -> str:
    if el is None:
        return default
    found = el.find(path)
    return (found.text or "").strip() if found is not None and found.text else default


def _money(el: ET.Element | None, path: str) -> float:
    try:
        return float(_text(el, path, "0").replace(",", "."))
    except ValueError:
        return 0.0


def _party(el: ET.Element | None) -> dict:
    if el is None:
        return {}
    address = el.find("enderEmit")
    if address is None:
        address = el.find("enderDest")
    return {
        "name": _text(el, "xNome"), "fantasy": _text(el, "xFant"), "cnpj": _text(el, "CNPJ"),
        "cpf": _text(el, "CPF"), "foreign": _text(el, "idEstrangeiro"), "ie": _text(el, "IE"),
        "crt": _text(el, "CRT"), "ind_ie": _text(el, "indIEDest"),
        "city": _text(address, "xMun"), "uf": _text(address, "UF"),
    }


def parse(root: ET.Element) -> NfeInfo:
    """Lê nfeProc (nota + protocolo) ou só a NFe assinada."""
    if root.tag == "procEventoNFe" or root.tag == "evento":
        raise XmlProblem("este XML é de um **evento** (cancelamento, carta de correção ou manifestação), "
                         "não da nota. Arraste o XML da nota (o que termina em -procNFe.xml, ou -nfe.xml)")
    nfe = root if root.tag == "NFe" else root.find(".//NFe")
    inf = nfe.find("infNFe") if nfe is not None else None
    if inf is None:
        if root.tag in ("CFe", "envCFe") or root.find(".//infCFe") is not None:
            raise XmlProblem("este é um **CF-e SAT**, não uma NF-e/NFC-e: o `/xml` lê só NF-e e NFC-e")
        if root.find(".//infCte") is not None:
            raise XmlProblem("este é um **CT-e**, não uma NF-e/NFC-e: o `/xml` lê só NF-e e NFC-e")
        raise XmlProblem("não achei a nota (`infNFe`) neste XML. Confira se é mesmo o XML de uma NF-e ou NFC-e")
    info = NfeInfo()
    ide = inf.find("ide")
    info.model = _text(ide, "mod")
    info.number = _text(ide, "nNF")
    info.series = _text(ide, "serie")
    info.issued = _text(ide, "dhEmi") or _text(ide, "dEmi")
    info.environment = _text(ide, "tpAmb")
    info.emission_type = _text(ide, "tpEmis")
    info.purpose = _text(ide, "finNFe")
    info.operation = _text(ide, "natOp")
    info.uf_code = _text(ide, "cUF")
    info.key = nfe_key.clean(inf.get("Id", ""))
    info.issuer = _party(inf.find("emit"))
    info.recipient = _party(inf.find("dest"))
    tot = inf.find("total/ICMSTot")
    names = ("vBC", "vICMS", "vICMSDeson", "vFCP", "vBCST", "vST", "vFCPST", "vProd", "vFrete", "vSeg",
             "vDesc", "vII", "vIPI", "vIPIDevol", "vPIS", "vCOFINS", "vOutro", "vNF", "vTotTrib")
    info.totals = {n: _money(tot, n) for n in names} if tot is not None else {}
    issqn = inf.find("total/ISSQNtot")
    if issqn is not None:
        info.totals["vServ"] = _money(issqn, "vServ")
        info.totals["vISS"] = _money(issqn, "vISS")
    details = inf.findall("det")
    info.items = len(details)
    for pay in inf.findall("pag/detPag"):
        info.payments.append((_text(pay, "tPag"), _money(pay, "vPag")))
    info.change = _money(inf.find("pag"), "vTroco")
    prot = root.find(".//protNFe/infProt")
    if prot is not None:
        info.protocol = {"status": _text(prot, "cStat"), "reason": _text(prot, "xMotivo"),
                         "number": _text(prot, "nProt"), "when": _text(prot, "dhRecbto"),
                         "key": _text(prot, "chNFe")}
    info.signed = nfe.find("Signature") is not None
    info.qr_code = bool(_text(nfe, "infNFeSupl/qrCode"))
    info.findings = _check(info, inf, ide, tot, details)
    return info


# ------------------------------------ conferência ------------------------------------ #
def _check(info: NfeInfo, inf, ide, tot, details) -> list[Finding]:
    out: list[Finding] = []
    for group, label in (("ide", "identificação (ide)"), ("emit", "emitente (emit)"),
                         ("total/ICMSTot", "totais (total/ICMSTot)")):
        if inf.find(group) is None:
            out.append(Finding("erro", f"Falta o grupo de {label}: a SEFAZ rejeita por falha de schema (215/225)."))
    if not details:
        out.append(Finding("erro", "A nota não tem nenhum item (`det`)."))
    if inf.find("pag") is None and info.model in ("55", "65"):
        out.append(Finding("erro", "Falta o grupo de pagamento (`pag`), obrigatório desde a versão 4.00."))

    if info.environment == "2":
        out.append(Finding("atenção", "Nota emitida em **homologação** (teste): não tem valor fiscal."))
    if not info.signed:
        out.append(Finding("atenção", "Sem assinatura digital (`Signature`): é a nota antes de assinar, não a enviada."))
    if info.model == "65" and not info.qr_code:
        out.append(Finding("erro", "NFC-e sem o QR Code (`infNFeSupl/qrCode`): a SEFAZ rejeita."))

    # emitente e destinatário
    issuer = info.issuer
    if issuer.get("cnpj") and not br_ids.cnpj_valid(issuer["cnpj"]):
        out.append(Finding("erro", f"CNPJ do emitente com dígito errado ({issuer['cnpj']}): rejeição 207."))
    if issuer.get("cpf") and not br_ids.cpf_valid(issuer["cpf"]):
        out.append(Finding("erro", f"CPF do emitente com dígito errado ({issuer['cpf']})."))
    dest = info.recipient
    if dest.get("cnpj") and not br_ids.cnpj_valid(dest["cnpj"]):
        out.append(Finding("erro", f"CNPJ do destinatário com dígito errado ({dest['cnpj']}): rejeição 208."))
    if dest.get("cpf") and not br_ids.cpf_valid(dest["cpf"]):
        out.append(Finding("erro", f"CPF do destinatário com dígito errado ({br_ids.format_cpf(dest['cpf'])}): rejeição 237."))
    if info.model == "55" and not dest:
        out.append(Finding("erro", "NF-e (modelo 55) sem destinatário (`dest`)."))

    # chave de acesso
    key = nfe_key.parse(info.key)
    if not info.key:
        out.append(Finding("erro", "Sem a chave de acesso (atributo `Id` do `infNFe`)."))
    elif key is None:
        out.append(Finding("erro", f"Chave de acesso com formato errado ({info.key}): precisa de 44 posições."))
    else:
        if not key.digit_ok:
            out.append(Finding("erro", f"Dígito verificador da chave errado: está {key.digit}, o certo é "
                                       f"{key.expected_digit} (rejeição 236)."))
        mismatches = []
        number = info.number.zfill(9) if info.number.isdigit() else info.number
        series = info.series.zfill(3) if info.series.isdigit() else info.series
        for label, in_key, in_note in (("UF", key.uf_code, info.uf_code), ("modelo", key.model, info.model),
                                       ("série", key.series, series), ("número", key.number, number),
                                       ("tipo de emissão", key.emission, info.emission_type),
                                       ("código numérico", key.code, _text(ide, "cNF").zfill(8) if ide is not None else "")):
            if in_note and in_key != in_note:
                mismatches.append(f"{label} (chave {in_key}, nota {in_note})")
        issuer_id = (issuer.get("cnpj") or "").upper() or (issuer.get("cpf") or "").zfill(14)
        if issuer_id and key.issuer != issuer_id:
            mismatches.append(f"CNPJ/CPF do emitente (chave {key.issuer}, nota {issuer_id})")
        month = re.match(r"\d{2}(\d{2})-(\d{2})", info.issued)
        if month and f"{month.group(1)}{month.group(2)}" != key.year_month:
            mismatches.append(f"ano e mês da emissão (chave {key.month_label}, nota {month.group(2)}/20{month.group(1)})")
        if mismatches:
            out.append(Finding("erro", "A chave não bate com os dados da nota (rejeição 502): " + "; ".join(mismatches) + "."))
        if info.protocol.get("key") and info.protocol["key"] != info.key:
            out.append(Finding("erro", "O protocolo é de outra chave: este XML juntou a nota com o retorno de outra."))

    # itens: NCM, CFOP e GTIN
    bad_gtin, bad_ncm, bad_cfop = [], [], []
    items_total = 0.0
    for n, det in enumerate(details, 1):
        prod = det.find("prod")
        if prod is None:
            continue
        if _text(prod, "indTot", "1") == "1":
            items_total += _money(prod, "vProd")
        for tag in ("cEAN", "cEANTrib"):
            gtin = _text(prod, tag)
            if gtin and gtin.upper() != "SEM GTIN" and not br_ids.gtin_valid(gtin):
                bad_gtin.append(f"item {det.get('nItem', n)} ({gtin})")
                break
        ncm = _text(prod, "NCM")
        if ncm and not re.fullmatch(r"\d{8}|00|\d{2}", ncm):
            bad_ncm.append(f"item {det.get('nItem', n)} ({ncm})")
        cfop = _text(prod, "CFOP")
        if cfop and not re.fullmatch(r"[1-7]\d{3}", cfop):
            bad_cfop.append(f"item {det.get('nItem', n)} ({cfop})")
    if bad_gtin:
        out.append(Finding("erro", "GTIN (código de barras) com dígito errado: " + ", ".join(bad_gtin[:5])
                           + ". Use o GTIN certo ou `SEM GTIN`."))
    if bad_ncm:
        out.append(Finding("erro", "NCM com formato errado (precisa de 8 dígitos): " + ", ".join(bad_ncm[:5]) + "."))
    if bad_cfop:
        out.append(Finding("erro", "CFOP com formato errado: " + ", ".join(bad_cfop[:5]) + "."))

    # totais
    t = info.totals
    if t and details and abs(items_total - t.get("vProd", 0)) > _MONEY_TOLERANCE:
        out.append(Finding("erro", f"Soma dos itens ({_brl(items_total)}) diferente do total dos produtos "
                                   f"({_brl(t.get('vProd', 0))}): rejeição 564."))
    if t:
        expected = (t.get("vProd", 0) - t.get("vDesc", 0) - t.get("vICMSDeson", 0) + t.get("vST", 0)
                    + t.get("vFCPST", 0) + t.get("vFrete", 0) + t.get("vSeg", 0) + t.get("vOutro", 0)
                    + t.get("vII", 0) + t.get("vIPI", 0) + t.get("vIPIDevol", 0) + t.get("vServ", 0))
        if abs(expected - t.get("vNF", 0)) > _MONEY_TOLERANCE:
            out.append(Finding("atenção", f"O total da nota ({_brl(t.get('vNF', 0))}) não fecha com a conta "
                                          f"produtos − descontos + impostos e despesas ({_brl(expected)}): "
                                          "confira (rejeição 610 quando a SEFAZ discorda)."))
    paid = sum(v for code, v in info.payments if code != "90")
    if t and info.payments and not all(code == "90" for code, _ in info.payments):
        if paid - info.change + _MONEY_TOLERANCE < t.get("vNF", 0):
            out.append(Finding("erro", f"Pagamentos ({_brl(paid)}) menores que o total da nota "
                                       f"({_brl(t.get('vNF', 0))}): rejeição 865."))
        elif info.model == "65" and abs(paid - info.change - t.get("vNF", 0)) > _MONEY_TOLERANCE:
            out.append(Finding("atenção", f"Troco informado ({_brl(info.change)}) não fecha: pagamentos "
                                          f"{_brl(paid)} − total {_brl(t.get('vNF', 0))} (rejeição 869 quando errado)."))

    # protocolo
    status = info.protocol.get("status", "")
    if not info.protocol:
        out.append(Finding("atenção", "Sem protocolo da SEFAZ (`protNFe`): este XML é só a nota, sem a autorização. "
                                      "Procure o arquivo -procNFe.xml ou consulte a chave no portal."))
    elif status in DENIED:
        out.append(Finding("erro", f"Uso **denegado** ({status} {info.protocol.get('reason', '')}): a nota não pode "
                                   "circular e a numeração fica queimada."))
    elif status not in AUTHORIZED:
        known = sefaz_rejections.lookup(status)
        fix = f" {known.fix}" if known and known.fix else f" Veja `/rejeicao {status}`."
        out.append(Finding("erro", f"A SEFAZ não autorizou: {status} {info.protocol.get('reason', '')}.{fix}"))
    return out


# ------------------------------------ resposta ------------------------------------ #
def _brl(value: float) -> str:
    text = f"{value:,.2f}"
    return "R$ " + text.replace(",", "X").replace(".", ",").replace("X", ".")


def _when(stamp: str) -> str:
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return stamp


def _doc(party: dict) -> str:
    if party.get("cnpj"):
        return "CNPJ " + br_ids.format_cnpj(party["cnpj"])
    if party.get("cpf"):
        return "CPF " + br_ids.format_cpf(party["cpf"])
    if party.get("foreign"):
        return "estrangeiro " + party["foreign"]
    return "sem CNPJ/CPF"


def to_markdown(info: NfeInfo, name: str = "") -> str:
    kind = nfe_key.MODELS.get(info.model, f"modelo {info.model}")
    title = f"🧾 **{kind} nº {info.number}, série {info.series}**"
    if info.issued:
        title += f", emitida em {_when(info.issued)}"
    lines = [title + (f" (`{name}`)" if name else ""), ""]
    status = info.protocol.get("status", "")
    if status in AUTHORIZED:
        lines.append(f"✅ **{AUTHORIZED[status]}**, protocolo {info.protocol.get('number', '?')}"
                     f" em {_when(info.protocol.get('when', ''))}.")
    elif info.protocol:
        lines.append(f"⛔ **{status} {info.protocol.get('reason', '')}**")
    else:
        lines.append("⚪ **Sem protocolo da SEFAZ** (só a nota, sem a autorização).")
    lines.append("")
    issuer, dest = info.issuer, info.recipient
    rows = ["| | |", "|---|---|"]
    emit_extra = [x for x in (issuer.get("fantasy"), f"IE {issuer['ie']}" if issuer.get("ie") else "",
                              CRT.get(issuer.get("crt", ""), ""),
                              "/".join(x for x in (issuer.get("city"), issuer.get("uf")) if x)) if x]
    rows.append(f"| **Emitente** | {issuer.get('name', '?')} · {_doc(issuer)}"
                + (f" ({', '.join(emit_extra)})" if emit_extra else "") + " |")
    if dest:
        dest_place = "/".join(x for x in (dest.get("city"), dest.get("uf")) if x)
        rows.append(f"| **Destinatário** | {dest.get('name') or 'sem nome'} · {_doc(dest)}"
                    + (f" ({dest_place})" if dest_place else "") + " |")
    else:
        rows.append("| **Destinatário** | não informado (consumidor não identificado) |")
    if info.operation:
        purpose = PURPOSE.get(info.purpose, "")
        rows.append(f"| **Operação** | {info.operation}" + (f" · nota {purpose}" if purpose and purpose != "normal" else "")
                    + " |")
    emission = nfe_key.EMISSION_TYPES.get(info.emission_type, info.emission_type)
    if info.emission_type and info.emission_type != "1":
        rows.append(f"| **Emissão** | {emission} |")
    if info.environment:
        rows.append(f"| **Ambiente** | {'produção' if info.environment == '1' else 'homologação (teste)'} |")
    t = info.totals
    if t:
        rows.append(f"| **Itens** | {info.items} |")
        rows.append(f"| **Produtos** | {_brl(t.get('vProd', 0))} |")
        for label, tag in (("Desconto", "vDesc"), ("Frete", "vFrete"), ("Seguro", "vSeg"),
                           ("Outras despesas", "vOutro"), ("Serviços", "vServ")):
            if t.get(tag):
                rows.append(f"| {label} | {_brl(t[tag])} |")
        rows.append(f"| **Total da nota** | **{_brl(t.get('vNF', 0))}** |")
        taxes = [f"{label} {_brl(t[tag])}" for label, tag in (
            ("ICMS", "vICMS"), ("ICMS-ST", "vST"), ("FCP", "vFCP"), ("FCP-ST", "vFCPST"), ("IPI", "vIPI"),
            ("PIS", "vPIS"), ("COFINS", "vCOFINS"), ("ISS", "vISS"), ("II", "vII")) if t.get(tag)]
        rows.append(f"| **Impostos** | {', '.join(taxes) if taxes else 'nenhum destacado'}"
                    + (f" · tributos aproximados {_brl(t['vTotTrib'])}" if t.get("vTotTrib") else "") + " |")
    if info.payments:
        pays = ", ".join(f"{PAYMENT.get(code, 'forma ' + code)} {_brl(value)}" for code, value in info.payments)
        rows.append(f"| **Pagamento** | {pays}" + (f" · troco {_brl(info.change)}" if info.change else "") + " |")
    if info.key:
        rows.append(f"| **Chave** | `{info.key}` |")
    lines += rows
    errors = [f for f in info.findings if f.level == "erro"]
    warnings = [f for f in info.findings if f.level != "erro"]
    lines.append("")
    if not info.findings:
        lines.append("Nada de estranho na estrutura: totais, pagamento, chave e documentos conferem.")
    else:
        if errors:
            lines.append(f"**⚠ Problemas ({len(errors)}):**")
            lines += [f"- {f.text}" for f in errors]
        if warnings:
            if errors:
                lines.append("")
            lines.append("**Atenção:**")
            lines += [f"- {f.text}" for f in warnings]
    lines += ["", "*Conferência local, sem a SEFAZ: valida estrutura, somas e dígitos, não as regras de cada UF.*"]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines))


def looks_like_nfe(head: bytes | str) -> bool:
    """Para o arrastar: o começo do arquivo parece de uma NF-e/NFC-e?"""
    data = head.encode("utf-8", "ignore") if isinstance(head, str) else head
    return any(tag in data for tag in (b"<nfeProc", b"<NFe", b"<infNFe", b":nfeProc", b":NFe"))


def command(arg: str) -> str:
    raw = arg.strip().strip('"').strip("'")
    if not raw:
        return USAGE
    if raw.lstrip().startswith("<"):
        name, data = "", raw.encode("utf-8")
    else:
        path = Path(raw).expanduser()
        if not path.is_file():
            return f"⚠ Arquivo não encontrado: `{path}`\n\n{USAGE}"
        try:
            if path.stat().st_size > MAX_BYTES:
                return "⚠ O arquivo tem mais de 5 MB: não parece o XML de uma nota."
            data = path.read_bytes()
        except OSError as exc:
            return f"⚠ Não foi possível ler o arquivo: {exc}"
        name = path.name
    try:
        info = parse(load(data))
    except XmlProblem as exc:
        return f"⚠ {str(exc)[0].upper()}{str(exc)[1:]}."
    return to_markdown(info, name)
