"""v0.96.0: /chave separa a chave de acesso e confere o dígito verificador."""
import core.agent as agent_mod
from core import br_ids, nfe_key
from core.config import AppSettings
from tests.nfe_sample import make_key


def test_report_good_key():
    key = make_key(number="1234", series="1", model="65")
    reply = nfe_key.report(" ".join(key[i:i + 4] for i in range(0, 44, 4)))
    assert reply.startswith("🔑 **Chave de acesso de NFC-e** nº 1234, série 1, GO, 12/2026")
    assert "| UF | 52 | GO |" in reply and "CNPJ 11.222.333/0001-81 ✅" in reply
    assert "| Tipo de emissão | 1 | normal |" in reply and "✅ confere" in reply


def test_report_wrong_digit_shows_the_right_one():
    key = make_key()
    wrong = key[:-1] + str((int(key[-1]) + 3) % 10)
    reply = nfe_key.report(wrong)
    assert f"o certo é **{key[-1]}**" in reply and "(**236**)" in reply


def test_report_finds_key_in_text_and_prefix():
    key = make_key(emission="9")
    assert "contingência off-line da NFC-e" in nfe_key.report(f"Id=\"NFe{key}\"")
    assert "nº 1234" in nfe_key.report(f"a chave {key} deu erro")


def test_report_issuer_cpf_and_alphanumeric():
    cpf_key = make_key(cnpj="000" + "52998224725")
    assert "CPF 529.982.247-25 ✅" in nfe_key.report(cpf_key)
    cnpj = "12ABC34501DE35"
    assert br_ids.cnpj_valid(cnpj)
    alpha = make_key(cnpj=cnpj)
    reply = nfe_key.report(alpha)
    assert "CNPJ alfanumérico 12.ABC.345/01DE-35 ✅" in reply and "✅ confere" in reply


def test_report_bad_input():
    assert nfe_key.report("").startswith("Uso:")
    assert "veio com 10 posições" in nfe_key.report("1234567890")
    odd = make_key(uf="99", year_month="2613", model="99")
    reply = nfe_key.report(odd)
    assert "código de UF que não existe" in reply and "mês inválido" in reply and "modelo desconhecido" in reply


def test_agent_command(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "🔑 **Chave de acesso de NF-e**" in agent.invoke("/chave " + make_key())
