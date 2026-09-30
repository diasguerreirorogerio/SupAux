import pytest

from core.privacy import mask_sensitive


@pytest.mark.parametrize("text, expected", [
    ("CPF 529.982.247-25", "CPF [CPF]"),
    ("cpf 52998224725.", "cpf [CPF]."),
    ("CNPJ 11.222.333/0001-81", "CNPJ [CNPJ]"),
    ("cnpj 11222333000181, ok", "cnpj [CNPJ], ok"),
    ("maria.silva@empresa.com.br", "m***@empresa.com.br"),
    ("visa 4111 1111 1111 1111", "visa [CARTÃO]"),
    ("master 5555555555554444", "master [CARTÃO]"),
    ("amex 378282246310005", "amex [CARTÃO]"),
    ("tel (11) 98765-4321", "tel [TELEFONE]"),
    ("fixo 11 3456-7890", "fixo [TELEFONE]"),
    ("+55 11 91234-5678", "[TELEFONE]"),
])
def test_masks_personal_data(text, expected):
    assert mask_sensitive(text) == expected


@pytest.mark.parametrize("text", [
    "pedido 12345678901",            # 11 dígitos que não são CPF válido
    "nota 12345678901234",           # 14 dígitos que não são CNPJ válido
    "id 20260930123456",             # ID numérico longo (não é cartão)
    "protocolo 1234567890123",
    "versão 4.2.1, porta 5432, data 2026-09-30",
    "valor 1.234.567.890,12",
    "SELECT * FROM usuarios WHERE id = 42",
])
def test_keeps_technical_data_intact(text):
    assert mask_sensitive(text) == text


def test_masks_inside_markdown_tables():
    table = "| login | cpf | email |\n|---|---|---|\n| maria | 529.982.247-25 | maria@x.com |"
    masked = mask_sensitive(table)
    assert "529.982.247-25" not in masked and "maria@x.com" not in masked
    assert "| maria | [CPF] | m***@x.com |" in masked
