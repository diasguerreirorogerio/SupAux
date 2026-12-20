"""XML de NF-e/NFC-e de exemplo para os testes (chave e dígitos calculados de verdade)."""
from __future__ import annotations

from core import br_ids, nfe_key

CNPJ_EMIT = "11222333000181"  # dígitos válidos
CNPJ_DEST = "11444777000161"
CPF_DEST = "52998224725"


def make_key(cnpj: str = CNPJ_EMIT, model: str = "55", series: str = "1", number: str = "1234",
             year_month: str = "2612", uf: str = "52", emission: str = "1", code: str = "12345678") -> str:
    first = f"{uf}{year_month}{cnpj.upper():>014}{model}{int(series):03d}{int(number):09d}{emission}{code}"
    return first + str(nfe_key.check_digit(first))


def nfe_xml(*, model: str = "55", number: str = "1234", series: str = "1", key: str | None = None,
            cnpj: str = CNPJ_EMIT, dest_cnpj: str | None = CNPJ_DEST, dest_cpf: str | None = None,
            items: list[tuple[str, float]] | None = None, total: float | None = None,
            payments: list[tuple[str, float]] | None = None, change: float = 0.0,
            status: str | None = "100", reason: str = "Autorizado o uso da NF-e", env: str = "1",
            signed: bool = True, qr: bool = True, gtin: str = "SEM GTIN", ncm: str = "22021000",
            issued: str = "2026-12-18T10:00:00-03:00", protocol_key: str | None = None,
            namespace: bool = True) -> str:
    items = items if items is not None else [("Refrigerante 2L", 10.0), ("Pão francês", 5.5)]
    products = round(sum(v for _, v in items), 2)
    total = products if total is None else total
    payments = payments if payments is not None else [("01", total)]
    key = key or make_key(cnpj=cnpj, model=model, series=series, number=number)
    dets = "".join(
        f'<det nItem="{n}"><prod><cProd>{n}</cProd><cEAN>{gtin}</cEAN><xProd>{name}</xProd><NCM>{ncm}</NCM>'
        f"<CFOP>5102</CFOP><uCom>UN</uCom><qCom>1</qCom><vUnCom>{value:.2f}</vUnCom><vProd>{value:.2f}</vProd>"
        f"<cEANTrib>{gtin}</cEANTrib><indTot>1</indTot></prod></det>"
        for n, (name, value) in enumerate(items, 1))
    if dest_cpf:
        dest = f"<dest><CPF>{dest_cpf}</CPF><xNome>Maria da Silva</xNome><indIEDest>9</indIEDest></dest>"
    elif dest_cnpj:
        dest = (f"<dest><CNPJ>{dest_cnpj}</CNPJ><xNome>Mercado Sol Ltda</xNome><enderDest><xMun>Anápolis</xMun>"
                "<UF>GO</UF></enderDest><indIEDest>1</indIEDest><IE>109876543</IE></dest>")
    else:
        dest = ""
    pays = "".join(f"<detPag><tPag>{code}</tPag><vPag>{value:.2f}</vPag></detPag>" for code, value in payments)
    pag = f"<pag>{pays}" + (f"<vTroco>{change:.2f}</vTroco>" if change else "") + "</pag>"
    supl = "<infNFeSupl><qrCode>https://nfe.sefaz.go.gov.br/nfeweb/sites/nfce/d?p=x</qrCode></infNFeSupl>" if qr else ""
    sign = '<Signature xmlns="http://www.w3.org/2000/09/xmldsig#"><SignedInfo/></Signature>' if signed else ""
    ns = ' xmlns="http://www.portalfiscal.inf.br/nfe"' if namespace else ""
    nfe = (f'<NFe{ns}><infNFe versao="4.00" Id="NFe{key}"><ide><cUF>52</cUF><cNF>12345678</cNF>'
           f"<natOp>Venda de mercadoria</natOp><mod>{model}</mod><serie>{series}</serie><nNF>{number}</nNF>"
           f"<dhEmi>{issued}</dhEmi><tpNF>1</tpNF><tpEmis>1</tpEmis><tpAmb>{env}</tpAmb><finNFe>1</finNFe></ide>"
           f"<emit><CNPJ>{cnpj}</CNPJ><xNome>Padaria Silva Ltda</xNome><xFant>Padaria Silva</xFant>"
           "<enderEmit><xMun>Goiânia</xMun><UF>GO</UF></enderEmit><IE>101234567</IE><CRT>1</CRT></emit>"
           f"{dest}{dets}<total><ICMSTot><vBC>0.00</vBC><vICMS>0.00</vICMS><vICMSDeson>0.00</vICMSDeson>"
           f"<vFCP>0.00</vFCP><vBCST>0.00</vBCST><vST>0.00</vST><vFCPST>0.00</vFCPST><vProd>{products:.2f}</vProd>"
           "<vFrete>0.00</vFrete><vSeg>0.00</vSeg><vDesc>0.00</vDesc><vII>0.00</vII><vIPI>0.00</vIPI>"
           "<vIPIDevol>0.00</vIPIDevol><vPIS>0.00</vPIS><vCOFINS>0.00</vCOFINS><vOutro>0.00</vOutro>"
           f"<vNF>{total:.2f}</vNF><vTotTrib>2.10</vTotTrib></ICMSTot></total>{pag}</infNFe>{supl}{sign}</NFe>")
    if status is None:
        return nfe
    prot = (f'<protNFe versao="4.00"><infProt><tpAmb>{env}</tpAmb><chNFe>{protocol_key or key}</chNFe>'
            f"<dhRecbto>2026-12-18T10:00:05-03:00</dhRecbto><nProt>152260000123456</nProt>"
            f"<cStat>{status}</cStat><xMotivo>{reason}</xMotivo></infProt></protNFe>")
    return f'<?xml version="1.0" encoding="UTF-8"?><nfeProc versao="4.00"{ns}>{nfe}{prot}</nfeProc>'


assert br_ids.cnpj_valid(CNPJ_EMIT) and br_ids.cnpj_valid(CNPJ_DEST) and br_ids.cpf_valid(CPF_DEST)
