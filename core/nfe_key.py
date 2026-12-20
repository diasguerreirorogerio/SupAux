"""Chave de acesso de 44 posições (NF-e, NFC-e, CT-e, MDF-e): partes e dígito verificador.

    cUF(2) AAMM(4) CNPJ/CPF(14) modelo(2) série(3) número(9) tpEmis(1) código(8) DV(1)

O CNPJ alfanumérico deixa letras nas posições do CNPJ; o DV usa o valor ASCII - 48 de cada
caractere, como o do próprio CNPJ.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

UF_CODES = {
    "11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP", "17": "TO",
    "21": "MA", "22": "PI", "23": "CE", "24": "RN", "25": "PB", "26": "PE", "27": "AL", "28": "SE",
    "29": "BA", "31": "MG", "32": "ES", "33": "RJ", "35": "SP", "41": "PR", "42": "SC", "43": "RS",
    "50": "MS", "51": "MT", "52": "GO", "53": "DF",
}
MODELS = {"55": "NF-e", "65": "NFC-e", "57": "CT-e", "67": "CT-e OS", "58": "MDF-e", "59": "CF-e SAT",
          "66": "NF3e", "62": "NFCom"}
EMISSION_TYPES = {
    "1": "normal",
    "2": "contingência FS-IA (formulário de segurança)",
    "3": "regime especial NFF",
    "4": "contingência EPEC",
    "5": "contingência FS-DA (formulário de segurança)",
    "6": "contingência SVC-AN",
    "7": "contingência SVC-RS",
    "9": "contingência off-line da NFC-e",
}
_KEY = re.compile(r"(?<!\d)(\d{6}[0-9A-Z]{12}\d{26})(?!\d)")


def clean(text: str) -> str:
    """Tira espaços, pontos e o prefixo NFe/CTe do atributo Id."""
    raw = re.sub(r"[\s.\-/]", "", str(text or "")).upper()
    raw = re.sub(r"^(NFE|CTE|MDFE|NFCE)", "", raw)
    return raw


def find(text: str) -> str:
    """Primeira chave de 44 posições num texto colado ('' se não houver)."""
    match = _KEY.search(re.sub(r"[\s.]", "", str(text or "").upper()))
    return match.group(1) if match else ""


def check_digit(first43: str) -> int:
    weights = [2, 3, 4, 5, 6, 7, 8, 9]
    total = sum((ord(c) - 48) * weights[i % 8] for i, c in enumerate(reversed(first43)))
    digit = 11 - total % 11
    return 0 if digit >= 10 else digit


def well_formed(key: str) -> bool:
    return bool(re.fullmatch(r"\d{6}[0-9A-Z]{12}\d{26}", key or ""))


@dataclass
class AccessKey:
    raw: str
    uf_code: str
    year_month: str  # AAMM
    issuer: str      # CNPJ (ou CPF com 000 na frente)
    model: str
    series: str
    number: str
    emission: str
    code: str
    digit: str

    @property
    def uf(self) -> str:
        return UF_CODES.get(self.uf_code, "")

    @property
    def expected_digit(self) -> int:
        return check_digit(self.raw[:43])

    @property
    def digit_ok(self) -> bool:
        return self.digit.isdigit() and int(self.digit) == self.expected_digit

    @property
    def month_label(self) -> str:
        return f"{self.year_month[2:]}/20{self.year_month[:2]}"


def parse(text: str) -> AccessKey | None:
    key = clean(text)
    if not well_formed(key):
        return None
    return AccessKey(key, key[0:2], key[2:6], key[6:20], key[20:22], key[22:25], key[25:34],
                     key[34], key[35:43], key[43])


# ------------------------------------ /chave ------------------------------------ #
USAGE = ("Uso: `/chave 5226 1211 2223 3300 0181 5500 1000 0012 3411 2345 6781` (as 44 posições da chave de "
         "acesso, com ou sem espaços; dá para colar o texto onde ela aparece).")


def _issuer_line(issuer: str) -> str:
    from core import br_ids

    if issuer.startswith("000") and issuer.isdigit() and not br_ids.cnpj_valid(issuer) \
            and br_ids.cpf_valid(issuer[3:]):
        return f"CPF {br_ids.format_cpf(issuer[3:])} ✅"
    mark = "✅" if br_ids.cnpj_valid(issuer) else "⚠ dígito do CNPJ não confere"
    kind = "CNPJ alfanumérico" if br_ids.cnpj_is_alphanumeric(issuer) else "CNPJ"
    return f"{kind} {br_ids.format_cnpj(issuer)} {mark}"


def report(text: str) -> str:
    raw = clean(text)
    key = parse(raw) or parse(find(text))
    if key is None:
        size = len(re.sub(r"[^0-9A-Za-z]", "", clean(text)))
        if not text.strip():
            return USAGE
        hint = f" (veio com {size} posições)" if size and size != 44 else ""
        return f"⚠ Não achei uma chave de acesso de 44 posições{hint}.\n\n{USAGE}"
    model = MODELS.get(key.model, "modelo desconhecido")
    uf = key.uf or "código de UF que não existe"
    month_ok = 1 <= int(key.year_month[2:]) <= 12
    rows = ["| Parte | Valor | |", "|---|---|---|",
            f"| UF | {key.uf_code} | {uf}{'' if key.uf else ' ⚠'} |",
            f"| Ano e mês | {key.year_month} | {key.month_label if month_ok else 'mês inválido ⚠'} |",
            f"| Emitente | {key.issuer} | {_issuer_line(key.issuer)} |",
            f"| Modelo | {key.model} | {model}{'' if key.model in MODELS else ' ⚠'} |",
            f"| Série | {key.series} | {int(key.series)} |",
            f"| Número | {key.number} | {int(key.number)} |",
            f"| Tipo de emissão | {key.emission} | {EMISSION_TYPES.get(key.emission, 'desconhecido ⚠')} |",
            f"| Código numérico | {key.code} | |",
            f"| Dígito verificador | {key.digit} | "
            + ("✅ confere" if key.digit_ok else f"⚠ errado: o certo é **{key.expected_digit}**") + " |"]
    head = f"🔑 **Chave de acesso de {model}** nº {int(key.number)}, série {int(key.series)}, {uf}, {key.month_label}"
    lines = [head, "", f"`{key.raw}`", "", *rows, ""]
    if key.digit_ok:
        lines.append("A chave está bem formada. Para saber se a nota foi autorizada, consulte a chave no portal da "
                     "SEFAZ ou abra o XML com `/xml`.")
    else:
        lines.append("Com esse dígito a SEFAZ rejeita a nota (**236**). Se a chave foi digitada, confira os números; "
                     "se veio do sistema emissor, o defeito é dele.")
    return "\n".join(lines)
