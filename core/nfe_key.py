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
