"""`/rejeicao`: tabela offline dos códigos de retorno da SEFAZ (NF-e e NFC-e) com a causa e a correção.

    /rejeicao 539          o que é e como resolver
    /rejeicao duplicidade  procura no texto
    /rejeicao              os códigos que mais aparecem no suporte

A tabela traz os códigos mais comuns, com o texto do Manual de Orientação do Contribuinte (MOC)
resumido. A equipe pode acrescentar ou corrigir códigos num arquivo de texto, uma linha por código:

    539 | Duplicidade de NF-e com diferença na chave de acesso | Consulte a chave que a SEFAZ citou...

O arquivo `rejeicoes.txt` na pasta da equipe vale para todos; `data/rejeicoes.txt`, só neste
computador. Linha começando com `#` é comentário.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

LOCAL_FILE = Path("data/rejeicoes.txt")
USAGE = ("Uso: `/rejeicao 539` (o código que a SEFAZ devolveu) ou `/rejeicao duplicidade` "
         "(procura no texto). Sem nada, mostra os mais comuns.")


@dataclass
class Rejection:
    code: str
    text: str
    fix: str
    source: str = ""  # "" = tabela do SupAux; senão o arquivo da equipe/local


# (código, texto da SEFAZ resumido, causa e correção mais comum)
_TABLE: list[tuple[str, str, str]] = [
    ("100", "Autorizado o uso da NF-e", "Nota válida. Guarde o XML com o protocolo (-procNFe.xml)."),
    ("101", "Cancelamento de NF-e homologado", "A nota está cancelada. Não precisa fazer mais nada."),
    ("102", "Inutilização de número homologada", "A faixa de números foi inutilizada e não pode mais ser usada."),
    ("103", "Lote recebido com sucesso", "A SEFAZ recebeu e ainda vai processar: consulte o recibo daqui a alguns segundos."),
    ("104", "Lote processado", "Veja o resultado de cada nota do lote (o cStat de cada uma)."),
    ("105", "Lote em processamento", "Espere alguns segundos e consulte o recibo de novo. Não reenvie a nota."),
    ("107", "Serviço em operação", "A SEFAZ está no ar."),
    ("108", "Serviço paralisado momentaneamente", "Instabilidade curta na SEFAZ: espere alguns minutos ou emita em contingência."),
    ("109", "Serviço paralisado sem previsão", "SEFAZ fora do ar: emita em contingência (SVC para NF-e, off-line para NFC-e) e transmita depois."),
    ("110", "Uso denegado", "Irregularidade cadastral do emitente ou do destinatário. A numeração fica queimada; o contador precisa regularizar na SEFAZ."),
    ("135", "Evento registrado e vinculado à NF-e", "O evento (cancelamento, carta de correção, manifestação) foi aceito."),
    ("150", "Autorizado o uso da NF-e, autorização fora de prazo", "Nota válida, autorizada depois do prazo (contingência transmitida tarde)."),
    ("155", "Cancelamento homologado fora de prazo", "Cancelada, mas depois do prazo normal: a SEFAZ pode cobrar justificativa."),
    ("204", "Duplicidade de NF-e", "Esse número e série já foram autorizados. Consulte a chave: muitas vezes a nota foi autorizada e o retorno se perdeu. Se for outra venda, use o próximo número."),
    ("206", "NF-e já está inutilizada na base de dados da SEFAZ", "O número foi inutilizado antes: emita com o próximo número livre."),
    ("207", "CNPJ do emitente inválido", "Confira o CNPJ da empresa no cadastro do emissor (dígito verificador)."),
    ("208", "CNPJ do destinatário inválido", "Confira o CNPJ no cadastro do cliente (dígito verificador)."),
    ("209", "IE do emitente inválida", "Inscrição estadual da empresa errada ou com formato da UF errado no cadastro do emissor."),
    ("210", "IE do destinatário inválida", "Confira a inscrição estadual do cliente. Se ele for isento, informe ISENTO ou deixe sem IE conforme o indIEDest."),
    ("213", "CNPJ-Base do emitente difere do CNPJ-Base do certificado digital", "O certificado instalado é de outra empresa (ou de outra raiz de CNPJ). Selecione o certificado certo no emissor."),
    ("214", "Tamanho da mensagem excedeu o limite estabelecido", "Lote grande demais (limite de 500 KB): envie menos notas por lote ou reduza as informações complementares."),
    ("215", "Falha no schema XML", "Algum campo está fora do formato do layout. O retorno costuma dizer qual tag: corrija esse campo no cadastro ou atualize o emissor."),
    ("217", "NF-e não consta na base de dados da SEFAZ", "A nota não foi autorizada (ou foi enviada para outra UF/ambiente). Confira a chave e o ambiente antes de cancelar ou consultar."),
    ("218", "NF-e já está cancelada na base de dados da SEFAZ", "A nota já foi cancelada: baixe o XML do cancelamento em vez de cancelar de novo."),
    ("225", "Falha no schema XML da NF-e", "Um campo da nota está fora do formato. Veja a tag citada no retorno, corrija o cadastro e reenvie."),
    ("228", "Data de emissão muito atrasada", "A data de emissão está antiga demais para a SEFAZ aceitar. Confira a data e a hora do computador e emita com a data atual."),
    ("230", "IE do emitente não cadastrada", "A inscrição estadual da empresa não existe no cadastro da SEFAZ: confira com o contador."),
    ("231", "IE do emitente não vinculada ao CNPJ", "A IE informada é de outro CNPJ (filial trocada?): confira o cadastro da empresa no emissor."),
    ("233", "IE do destinatário não cadastrada", "A IE do cliente não existe na SEFAZ da UF dele: confira com o cliente ou consulte o Sintegra."),
    ("236", "Chave de acesso com dígito verificador inválido", "A chave foi montada errada pelo emissor. Use `/chave` para conferir; costuma ser defeito do sistema emissor."),
    ("237", "CPF do destinatário inválido", "Confira o CPF digitado na venda (dígito verificador)."),
    ("239", "Versão do arquivo XML não suportada", "O emissor está gerando um layout antigo: atualize o sistema."),
    ("240", "Cancelamento/Inutilização: irregularidade fiscal do emitente", "A empresa está irregular na SEFAZ: o contador precisa regularizar antes."),
    ("241", "Um número da faixa já foi utilizado", "Na inutilização, algum número da faixa já foi usado: tire esse número da faixa."),
    ("243", "XML mal formado", "O arquivo está quebrado (tag aberta, caractere inválido, & sem escape). Costuma ser caractere especial na descrição do produto ou nas informações complementares."),
    ("252", "Ambiente informado diverge do ambiente de recebimento", "Nota de homologação enviada para produção (ou o contrário): confira o ambiente configurado no emissor."),
    ("280", "Certificado transmissor inválido", "Certificado digital com problema: reinstale ou selecione de novo no emissor."),
    ("281", "Certificado transmissor com data de validade vencida", "Certificado vencido: o cliente precisa renovar. Veja os vencimentos com `/certificados`."),
    ("283", "Certificado transmissor: erro na cadeia de certificação", "Falta a cadeia de certificados ICP-Brasil no Windows: instale a cadeia da autoridade certificadora."),
    ("284", "Certificado transmissor revogado", "O certificado foi revogado pela certificadora: é preciso emitir outro."),
    ("290", "Certificado de assinatura inválido", "O certificado usado para assinar tem problema: reinstale ou selecione de novo."),
    ("291", "Certificado de assinatura com data de validade vencida", "Certificado vencido: renove. Veja os vencimentos com `/certificados`."),
    ("297", "Assinatura difere do calculado", "O XML foi alterado depois de assinado (ou a assinatura foi feita errado). Gere e assine a nota de novo, sem editar o arquivo."),
    ("298", "Assinatura difere do padrão do sistema", "Assinatura fora do padrão exigido: atualize o componente de assinatura do emissor."),
    ("301", "Uso denegado: irregularidade fiscal do emitente", "A empresa está irregular na SEFAZ. A numeração fica queimada; o contador precisa regularizar."),
    ("302", "Irregularidade fiscal do destinatário", "O cliente está irregular na SEFAZ da UF dele: confira a situação cadastral (`/cnpj`) antes de vender a prazo."),
    ("402", "XML com codificação diferente de UTF-8", "O emissor gravou o XML em outra codificação: configure UTF-8 (acentos costumam denunciar)."),
    ("404", "Uso de prefixo de namespace não permitido", "O XML usa prefixo (ns0:, nfe:) que a SEFAZ não aceita: atualize o componente que monta o XML."),
    ("464", "Código de hash no QR Code difere do calculado", "NFC-e com CSC (token) ou ID do CSC errado: confira o CSC de produção cadastrado no emissor com o do portal da SEFAZ."),
    ("502", "Erro na chave de acesso: Id não corresponde aos campos da nota", "A chave não bate com UF, data, CNPJ, modelo, série ou número da nota. Use `/xml` para ver qual campo difere."),
    ("528", "Valor do ICMS difere do produto da base de cálculo pela alíquota", "Arredondamento ou alíquota errada no item: confira a base, a alíquota e o valor do ICMS do item."),
    ("531", "Total da BC do ICMS difere do somatório dos itens", "O total da base de cálculo não fecha com os itens: confira descontos e itens com ICMS."),
    ("532", "Total do ICMS difere do somatório dos itens", "O total do ICMS não fecha com os itens (arredondamento ou item sem ICMS somado)."),
    ("533", "Total da BC do ICMS-ST difere do somatório dos itens", "Confira a base da substituição tributária nos itens."),
    ("534", "Total do ICMS-ST difere do somatório dos itens", "Confira o valor do ICMS-ST nos itens."),
    ("539", "Duplicidade de NF-e com diferença na chave de acesso", "Já existe nota com esse número e série, com outra chave (o código numérico ou a data mudou ao reenviar). Consulte a chave que a SEFAZ cita no retorno: se estiver autorizada, use aquela; não reenvie com chave nova."),
    ("564", "Total do produto/serviço difere do somatório dos itens", "A soma dos itens não fecha com o total: costuma ser arredondamento ou item que não compõe o total. Use `/xml` para ver a diferença."),
    ("590", "Informado CST para emissor do Simples Nacional (CRT=1)", "Empresa do Simples usa CSOSN, não CST: confira a tributação dos produtos ou o regime (CRT) da empresa."),
    ("591", "Informado CSOSN para emissor que não é do Simples Nacional", "Empresa do regime normal usa CST: confira o regime (CRT) no cadastro da empresa e a tributação dos produtos."),
    ("610", "Total da NF difere do somatório dos valores que compõem o total", "vNF não fecha com produtos − descontos + ST + frete + seguro + outras + IPI: confira os totais (`/xml` faz a conta)."),
    ("611", "cEAN inválido", "Código de barras (GTIN) do produto com dígito errado: corrija o cadastro ou informe SEM GTIN."),
    ("656", "Consumo indevido", "O emissor repetiu a mesma consulta muitas vezes. Espere cerca de 1 hora; se continuar, o sistema está em laço de consulta."),
    ("694", "Não informado o grupo de ICMS para a UF de destino", "Venda interestadual para consumidor final não contribuinte precisa do DIFAL (grupo ICMSUFDest)."),
    ("696", "Operação com não contribuinte deve indicar operação com consumidor final", "Cliente sem IE (indIEDest=9) exige indFinal=1 (consumidor final)."),
    ("704", "NFC-e com data e hora de emissão atrasada", "A NFC-e foi transmitida muito depois da emissão. Confira a hora e o fuso do computador; se estava sem internet, ela devia sair em contingência off-line."),
    ("778", "Informado NCM inexistente", "O NCM do produto não existe na tabela vigente: corrija o cadastro do produto."),
    ("806", "Operação com ICMS-ST sem informação do CEST", "Produto com substituição tributária precisa do CEST no cadastro."),
    ("865", "Total dos pagamentos menor que o total da nota", "As formas de pagamento não somam o total da nota: confira o fechamento da venda."),
    ("869", "Valor do troco incorreto", "Troco diferente de pagamentos − total: confira o fechamento da venda."),
    ("999", "Erro não catalogado", "Erro interno da SEFAZ: tente de novo em alguns minutos. Se repetir, consulte o status (`/sefaz`)."),
]
COMMON = ["539", "204", "225", "215", "704", "778", "297", "213", "281", "656", "610", "564"]


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text).lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def builtin() -> dict[str, Rejection]:
    return {code: Rejection(code, text, fix) for code, text, fix in _TABLE}


def read_extra(path: Path) -> dict[str, Rejection]:
    """Códigos de um arquivo `código | texto | correção` (linhas ruins são ignoradas)."""
    out: dict[str, Rejection] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return out
    except (OSError, UnicodeDecodeError) as exc:
        log.warning("Arquivo de rejeições ilegível (%s): %s", path, exc)
        return out
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) >= 2 and re.fullmatch(r"\d{3}", parts[0]) and parts[1]:
            out[parts[0]] = Rejection(parts[0], parts[1], " | ".join(parts[2:]).strip(), path.name)
    return out


def table(extra_files: list[Path | None] | None = None) -> dict[str, Rejection]:
    """Tabela do SupAux + arquivo da equipe + arquivo local (o último vale)."""
    found = builtin()
    for path in extra_files or []:
        if path is not None:
            found.update(read_extra(Path(path)))
    return found


def lookup(code: str, extra_files: list[Path | None] | None = None) -> Rejection | None:
    return table(extra_files).get(str(code).strip())


def search(words: str, rejections: dict[str, Rejection], limit: int = 8) -> list[Rejection]:
    terms = [t for t in _fold(words).split() if len(t) > 2]
    if not terms:
        return []
    scored = []
    for rej in rejections.values():
        haystack = _fold(f"{rej.text} {rej.fix}")
        title = _fold(rej.text)
        score = sum(2 if t in title else 1 for t in terms if t in haystack)
        if score and all(t in haystack for t in terms):
            scored.append((score, rej.code, rej))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [r for _, _, r in scored[:limit]]


def describe(rej: Rejection) -> str:
    origin = f" *(de {rej.source})*" if rej.source else ""
    head = "✅" if rej.code in ("100", "101", "102", "107", "135", "150") else "⛔"
    lines = [f"{head} **{rej.code}: {rej.text}**{origin}"]
    if rej.fix:
        lines += ["", rej.fix]
    return "\n".join(lines)


def command(arg: str, extra_files: list[Path | None] | None = None) -> str:
    arg = " ".join(arg.split())
    rejections = table(extra_files)
    footer = ("*Tabela resumida do Manual de Orientação do Contribuinte. Algumas UFs usam outro texto: "
              "confira o motivo (xMotivo) que veio no retorno. A equipe pode completar a tabela no "
              "arquivo `rejeicoes.txt` da pasta da equipe.*")
    if not arg:
        lines = ["**Rejeições mais comuns no suporte** (`/rejeicao <código>` mostra a correção):", "",
                 "| Código | O que é |", "|---|---|"]
        lines += [f"| {c} | {rejections[c].text} |" for c in COMMON if c in rejections]
        return "\n".join(lines + ["", footer])
    code = re.match(r"^(?:rejei\w*\s*:?\s*)?(\d{3})\b", _fold(arg))
    if code:
        rej = rejections.get(code.group(1))
        if rej:
            return describe(rej) + "\n\n" + footer
        return (f"O código **{code.group(1)}** não está na tabela do SupAux. Confira o motivo (xMotivo) que veio "
                "junto no retorno ou procure no Manual de Orientação do Contribuinte. Para a equipe toda ver da "
                f"próxima vez, acrescente uma linha no `rejeicoes.txt` da pasta da equipe: `{code.group(1)} | texto | correção`.")
    found = search(arg, rejections)
    if not found:
        return f"Nenhum código da tabela fala de *{arg}*.\n\n{USAGE}"
    if len(found) == 1:
        return describe(found[0]) + "\n\n" + footer
    lines = [f"**{len(found)} códigos falam de *{arg}*:**", "", "| Código | O que é |", "|---|---|"]
    lines += [f"| {r.code} | {r.text} |" for r in found]
    return "\n".join(lines + ["", "`/rejeicao <código>` mostra a correção."])


_IN_TEXT = re.compile(r"\brejei[cç][aã]o\s*:?\s*(\d{3})\b|\bc[oó]digo\s+(\d{3})\b.*\bsefaz\b|\bcstat\s*:?\s*(\d{3})\b",
                      re.IGNORECASE)


def mentioned_code(text: str) -> str:
    """'deu rejeição 539 na nota' -> '539' (para a resposta sem IA)."""
    match = _IN_TEXT.search(str(text))
    return next((g for g in match.groups() if g), "") if match else ""
