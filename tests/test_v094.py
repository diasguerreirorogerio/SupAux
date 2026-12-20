"""v0.94.0: /xml lê o XML da NF-e/NFC-e e aponta o que dá rejeição (sem IA e sem internet)."""
import pytest

import core.agent as agent_mod
from core import br_ids, nfe_key, nfe_xml
from core.config import AppSettings
from tests.nfe_sample import CNPJ_EMIT, CPF_DEST, make_key, nfe_xml as sample


def _read(text: str) -> nfe_xml.NfeInfo:
    return nfe_xml.parse(nfe_xml.load(text))


def _errors(info) -> str:
    return "\n".join(f.text for f in info.findings if f.level == "erro")


# ------------------------------- dígitos e chave ------------------------------- #
def test_cnpj_cpf_and_gtin_digits():
    assert br_ids.cnpj_valid("11.222.333/0001-81") and not br_ids.cnpj_valid("11.222.333/0001-82")
    assert not br_ids.cnpj_valid("00000000000000") and not br_ids.cnpj_valid("123")
    assert br_ids.cpf_valid("529.982.247-25") and not br_ids.cpf_valid("529.982.247-24")
    assert not br_ids.cpf_valid("111.111.111-11")
    assert br_ids.gtin_valid("7891000315507") and not br_ids.gtin_valid("7891000315508")
    assert br_ids.gtin_valid("96385074") and not br_ids.gtin_valid("SEM GTIN")
    assert br_ids.format_cnpj("11222333000181") == "11.222.333/0001-81"
    assert br_ids.format_cpf(CPF_DEST) == "529.982.247-25"


def test_alphanumeric_cnpj():
    # exemplo do material da Receita sobre o CNPJ alfanumérico
    assert br_ids.cnpj_check_digits("12ABC34501DE") == "35"
    assert br_ids.cnpj_valid("12.ABC.345/01DE-35") and br_ids.cnpj_is_alphanumeric("12ABC34501DE35")
    assert not br_ids.cnpj_valid("12.ABC.345/01DE-36")


def test_key_parts_and_digit():
    key = make_key(number="1234", series="2")
    parsed = nfe_key.parse("NFe" + key)
    assert parsed.uf == "GO" and parsed.model == "55" and parsed.series == "002" and parsed.number == "000001234"
    assert parsed.digit_ok and parsed.month_label == "12/2026"
    broken = key[:-1] + str((int(key[-1]) + 1) % 10)
    assert not nfe_key.parse(broken).digit_ok
    assert nfe_key.parse("123") is None
    assert nfe_key.find(f"chave: {key[:4]} {key[4:]} ok") == key


# --------------------------------- leitura --------------------------------- #
def test_authorized_note_without_problems():
    info = _read(sample())
    assert info.findings == []
    text = nfe_xml.to_markdown(info, "nota.xml")
    assert "NF-e nº 1234, série 1" in text and "Autorizado o uso" in text
    assert "Padaria Silva Ltda · CNPJ 11.222.333/0001-81" in text and "Simples Nacional" in text
    assert "Mercado Sol Ltda · CNPJ 11.444.777/0001-61" in text
    assert "R$ 15,50" in text and "Dinheiro R$ 15,50" in text and "Nada de estranho" in text


def test_works_without_namespace_and_without_protocol():
    info = _read(sample(namespace=False, status=None))
    assert info.protocol == {} and info.items == 2
    assert "Sem protocolo da SEFAZ" in nfe_xml.to_markdown(info)


def test_rejected_and_denied():
    info = _read(sample(status="539", reason="Rejeição: Duplicidade de NF-e com diferença na Chave de Acesso"))
    assert "não autorizou: 539" in _errors(info)
    assert "⛔ **539" in nfe_xml.to_markdown(info)
    assert "denegado" in _errors(_read(sample(status="301", reason="Uso Denegado")))


def test_totals_payment_and_items():
    info = _read(sample(items=[("A", 10.0), ("B", 5.0)], total=15.0))
    assert info.findings == []
    # total diferente da conta e pagamento a menos
    info = _read(sample(total=20.0, payments=[("17", 10.0)]))
    joined = " ".join(f.text for f in info.findings)
    assert "não fecha" in joined and "rejeição 865" in joined and "Pix" in nfe_xml.to_markdown(info)
    info = _read(sample(model="65", payments=[("01", 20.0)], change=1.0))
    assert "Troco informado" in " ".join(f.text for f in info.findings)
    info = _read(sample(model="65", payments=[("01", 20.0)], change=4.5))
    assert info.findings == []


def test_documents_gtin_ncm_cfop():
    info = _read(sample(dest_cpf="52998224724", gtin="7891000315508", ncm="2202"))
    errors = _errors(info)
    assert "CPF do destinatário com dígito errado" in errors and "rejeição 237" in errors
    assert "GTIN" in errors and "NCM com formato errado" in errors
    bad_emit = make_key(cnpj="11222333000182")
    info = _read(sample(cnpj="11222333000182", key=bad_emit))
    assert "CNPJ do emitente com dígito errado" in _errors(info)


def test_key_checks():
    key = make_key()
    wrong_digit = key[:-1] + str((int(key[-1]) + 1) % 10)
    assert "rejeição 236" in _errors(_read(sample(key=wrong_digit)))
    other_number = make_key(number="999")
    errors = _errors(_read(sample(key=other_number)))
    assert "não bate" in errors and "número (chave 000000999, nota 000001234)" in errors
    month = _errors(_read(sample(issued="2027-01-02T10:00:00-03:00")))
    assert "ano e mês da emissão" in month
    assert "outra chave" in _errors(_read(sample(protocol_key=make_key(number="77"))))


def test_homologation_unsigned_and_nfce_without_qr():
    info = _read(sample(model="65", env="2", signed=False, qr=False, dest_cnpj=None))
    joined = " ".join(f.text for f in info.findings)
    assert "homologação" in joined and "Sem assinatura" in joined and "QR Code" in joined
    assert "NFC-e" in nfe_xml.to_markdown(info) and "consumidor não identificado" in nfe_xml.to_markdown(info)
    assert "sem destinatário" in _errors(_read(sample(dest_cnpj=None)))


@pytest.mark.parametrize("text, expected", [
    ("<procEventoNFe><evento/></procEventoNFe>", "evento"),
    ("<CFe><infCFe/></CFe>", "CF-e SAT"),
    ("<cteProc><CTe><infCte/></CTe></cteProc>", "CT-e"),
    ("<qualquer/>", "não achei a nota"),
    ("<nfeProc><NFe>", "mal formado"),
    ('<!DOCTYPE x [<!ENTITY a "b">]><NFe/>', "DOCTYPE"),
])
def test_not_a_note(text, expected):
    with pytest.raises(nfe_xml.XmlProblem, match=expected):
        nfe_xml.parse(nfe_xml.load(text))


def test_looks_like_nfe():
    assert nfe_xml.looks_like_nfe(sample()[:300]) and nfe_xml.looks_like_nfe(b"<nfe:nfeProc")
    assert not nfe_xml.looks_like_nfe("<config><item/></config>")


# --------------------------------- comando --------------------------------- #
def test_command_reads_file(tmp_path):
    path = tmp_path / "52261211222333000181550010000012341123456781-procNFe.xml"
    path.write_text(sample(), encoding="utf-8")
    reply = nfe_xml.command(f'"{path}"')
    assert reply.startswith("🧾 **NF-e nº 1234") and path.name in reply
    assert "não encontrado" in nfe_xml.command(str(tmp_path / "nada.xml"))
    assert nfe_xml.command("").startswith("Uso:")
    assert nfe_xml.command("<procEventoNFe/>").startswith("⚠ Este XML é de um **evento**")


def test_agent_command(workdir, no_openai_key, tmp_path):
    path = tmp_path / "nota.xml"
    path.write_text(sample(model="65"), encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "/xml" in agent.command_names()
    assert "NFC-e nº 1234" in agent.invoke(f'/xml "{path}"')
    assert CNPJ_EMIT not in agent.invoke("/xml")  # sem arquivo: só o uso
