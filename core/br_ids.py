"""CPF, CNPJ (numérico e alfanumérico) e GTIN: dígito verificador e formatação.

O CNPJ alfanumérico (a Receita começa a emitir em julho de 2026) usa letras de A a Z nas 12
primeiras posições; o dígito verificador continua sendo dois números, calculados com o valor
de cada caractere = código ASCII - 48 (assim "0" a "9" valem 0 a 9 e "A" vale 17).
"""
from __future__ import annotations

import re

_CNPJ_CHARS = re.compile(r"^[0-9A-Z]{12}[0-9]{2}$")


def only_digits(text: str) -> str:
    return re.sub(r"\D", "", str(text or ""))


def clean_cnpj(text: str) -> str:
    """'12.ABC.345/01DE-35' -> '12ABC34501DE35' (sem pontuação, letras maiúsculas)."""
    return re.sub(r"[^0-9A-Za-z]", "", str(text or "")).upper()


def _value(char: str) -> int:
    return ord(char) - 48


def _mod11(values: list[int], weights: list[int]) -> int:
    rest = sum(v * w for v, w in zip(values, weights)) % 11
    return 0 if rest < 2 else 11 - rest


def cnpj_check_digits(first12: str) -> str:
    values = [_value(c) for c in first12]
    first = _mod11(values, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    second = _mod11(values + [first], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    return f"{first}{second}"


def cnpj_valid(text: str) -> bool:
    cnpj = clean_cnpj(text)
    if not _CNPJ_CHARS.match(cnpj) or len(set(cnpj)) == 1:
        return False
    return cnpj_check_digits(cnpj[:12]) == cnpj[12:]


def cnpj_is_alphanumeric(text: str) -> bool:
    return any(c.isalpha() for c in clean_cnpj(text))


def format_cnpj(text: str) -> str:
    cnpj = clean_cnpj(text)
    if len(cnpj) != 14:
        return str(text)
    return f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}"


def cpf_valid(text: str) -> bool:
    cpf = only_digits(text)
    if len(cpf) != 11 or len(set(cpf)) == 1:
        return False
    for size in (9, 10):
        total = sum(int(d) * w for d, w in zip(cpf[:size], range(size + 1, 1, -1)))
        digit = (total * 10) % 11 % 10
        if digit != int(cpf[size]):
            return False
    return True


def format_cpf(text: str) -> str:
    cpf = only_digits(text)
    if len(cpf) != 11:
        return str(text)
    return f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}"


def gtin_valid(text: str) -> bool:
    """GTIN-8, 12, 13 ou 14 (código de barras) com o dígito verificador certo."""
    code = str(text or "").strip()
    if not code.isdigit() or len(code) not in (8, 12, 13, 14):
        return False
    body, check = code[:-1], int(code[-1])
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check
