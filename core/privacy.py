"""Mascaramento de dados pessoais (LGPD) antes de enviar conteúdo à OpenAI.

Aplicado ao que as ferramentas devolvem ao LLM (resultados do banco e trechos
da base de conhecimento). O que o analista vê localmente — comandos `/sql`,
`/rodar`, modo offline — não é alterado.

Para reduzir falsos positivos, CPF/CNPJ sem pontuação só são mascarados quando
os dígitos verificadores batem, e cartões só quando passam no algoritmo de Luhn.
"""
from __future__ import annotations

import re

_EMAIL = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_CPF_FMT = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")
_CNPJ_FMT = re.compile(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b")
# Sequência de dígitos isolada: pontuação só "cola" se vier outro dígito (ex.: 1.234,56)
_DIGITS = re.compile(r"(?<!\d)(?<!\d[.,/-])\d{11,19}(?!\d)(?![.,/-]\d)")
# Bandeiras (prefixo, tamanhos): Visa, Mastercard (51-55 e 2221-2720), Amex, Discover/Elo/Hipercard
_CARD_PREFIX = re.compile(r"^(?:4\d{15}|5[1-5]\d{14}|2[2-7]\d{14}|3[47]\d{13}|6\d{15})$")
_CARD_SPACED = re.compile(r"\b(?:\d{4}[ -]){3}\d{1,7}\b")
_PHONE = re.compile(r"(?<!\d)(?:\+?55\s?)?\(?\d{2}\)?\s?9?\d{4}-\d{4}(?!\d)")


def mask_sensitive(text: str) -> str:
    if not text:
        return text
    text = _EMAIL.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", text)
    text = _CNPJ_FMT.sub("[CNPJ]", text)
    text = _CPF_FMT.sub("[CPF]", text)
    text = _CARD_SPACED.sub(lambda m: "[CARTÃO]" if _is_card(_only_digits(m.group())) else m.group(),
                            text)
    text = _DIGITS.sub(_mask_digit_run, text)
    text = _PHONE.sub("[TELEFONE]", text)
    return text


def _mask_digit_run(match: re.Match) -> str:
    digits = match.group()
    if len(digits) == 11 and _valid_cpf(digits):
        return "[CPF]"
    if len(digits) == 14 and _valid_cnpj(digits):
        return "[CNPJ]"
    if _is_card(digits):
        return "[CARTÃO]"
    return digits


def _is_card(digits: str) -> bool:
    return bool(_CARD_PREFIX.match(digits)) and _luhn(digits)


def _only_digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _valid_cpf(d: str) -> bool:
    if len(set(d)) == 1:
        return False
    for size in (9, 10):
        total = sum(int(d[i]) * (size + 1 - i) for i in range(size))
        if (total * 10 % 11) % 10 != int(d[size]):
            return False
    return True


def _valid_cnpj(d: str) -> bool:
    if len(set(d)) == 1:
        return False
    weights = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    for size in (12, 13):
        w = weights if size == 12 else [6] + weights
        rest = sum(int(d[i]) * w[i] for i in range(size)) % 11
        if (0 if rest < 2 else 11 - rest) != int(d[size]):
            return False
    return True


def _luhn(d: str) -> bool:
    if not 13 <= len(d) <= 19:
        return False
    total = 0
    for i, ch in enumerate(reversed(d)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0
