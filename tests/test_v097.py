"""v0.97.0: /cnpj confere o dígito e consulta os dados públicos (BrasilAPI), com cache e sem internet."""
import io
import json
import urllib.error

import core.agent as agent_mod
from core import cnpj_lookup as cl
from core.config import AppSettings
from core.notes import NoteBook

SAMPLE = {
    "cnpj": "11222333000181", "razao_social": "PADARIA SILVA LTDA", "nome_fantasia": "PADARIA SILVA",
    "descricao_situacao_cadastral": "ATIVA", "data_situacao_cadastral": "2015-03-10",
    "data_inicio_atividade": "2015-03-10", "cnae_fiscal": 1091102,
    "cnae_fiscal_descricao": "Fabricação de produtos de padaria e confeitaria",
    "natureza_juridica": "Sociedade Empresária Limitada", "descricao_porte": "MICRO EMPRESA",
    "descricao_tipo_de_logradouro": "RUA", "logradouro": "DAS FLORES", "numero": "10", "complemento": "",
    "bairro": "CENTRO", "cep": "74000000", "municipio": "GOIANIA", "uf": "GO",
    "opcao_pelo_simples": True, "opcao_pelo_mei": False,
    "qsa": [{"nome_socio": "JOAO DA SILVA", "cnpj_cpf_do_socio": "***123456**"}],
}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def opener_for(payload=None, error=None, calls=None):
    def open_url(request, timeout=None):
        if calls is not None:
            calls.append(request.full_url)
        if error is not None:
            raise error
        return FakeResponse(json.dumps(payload).encode("utf-8"))
    return open_url


def test_cpf_is_never_sent():
    calls = []
    reply = cl.command("529.982.247-25", opener=opener_for(SAMPLE, calls=calls))
    assert "o dígito confere" in reply and "não é consultado" in reply and calls == []
    assert "não confere" in cl.command("529.982.247-24", opener=opener_for(SAMPLE, calls=calls))
    assert calls == []


def test_invalid_cnpj_is_not_sent_and_shows_the_right_digits():
    calls = []
    reply = cl.command("11.222.333/0001-82", opener=opener_for(SAMPLE, calls=calls))
    assert "não confere" in reply and "final certo seria **81**" in reply and calls == []


def test_lookup_shows_public_data_without_partners(tmp_path):
    calls = []
    reply = cl.command("11.222.333/0001-81", cache_dir=tmp_path, opener=opener_for(SAMPLE, calls=calls))
    assert calls == ["https://brasilapi.com.br/api/cnpj/v1/11222333000181"]
    assert reply.startswith("🏢 **PADARIA SILVA LTDA** · CNPJ 11.222.333/0001-81")
    assert "✅ Situação cadastral: **Ativa** desde 10/03/2015" in reply
    assert "Simples Nacional | sim · MEI não" in reply and "RUA DAS FLORES, 10, CENTRO, Goiania / GO, CEP 74000-000" in reply
    assert "JOAO" not in reply and "sócio" not in reply.lower()


def test_cache_and_offline(tmp_path):
    calls = []
    cl.command("11222333000181", cache_dir=tmp_path, opener=opener_for(SAMPLE, calls=calls), now=1_000_000)
    again = cl.command("11222333000181", cache_dir=tmp_path, opener=opener_for(SAMPLE, calls=calls),
                       now=1_000_000 + 3600)
    assert len(calls) == 1 and "guardada por 7 dias" in again
    offline = urllib.error.URLError("sem rede")
    late = cl.command("11222333000181", cache_dir=tmp_path, opener=opener_for(error=offline),
                      now=1_000_000 + 8 * 86400)
    assert "Sem resposta do serviço agora" in late and "PADARIA SILVA" in late
    nothing = cl.command("11444777000161", cache_dir=tmp_path, opener=opener_for(error=offline))
    assert "o dígito confere, mas não consegui" in nothing and "sem internet" in nothing


def test_inactive_and_errors(tmp_path):
    closed = dict(SAMPLE, descricao_situacao_cadastral="BAIXADA",
                  descricao_motivo_situacao_cadastral="EXTINCAO POR ENCERRAMENTO LIQUIDACAO VOLUNTARIA")
    reply = cl.command("11222333000181", cache_dir=tmp_path, opener=opener_for(closed))
    assert "⛔ Situação cadastral: **Baixada**" in reply and "Extincao por encerramento" in reply
    not_found = urllib.error.HTTPError("u", 404, "nf", {}, None)
    assert "não tem esse CNPJ" in cl.command("11444777000161", cache_dir=tmp_path, opener=opener_for(error=not_found))


def test_disabled_lookup(tmp_path):
    calls = []
    reply = cl.command("11222333000181", url_template="", cache_dir=tmp_path, opener=opener_for(SAMPLE, calls=calls))
    assert "consulta da situação cadastral está desligada" in reply and calls == []


def test_client_notes(tmp_path):
    book = NoteBook(tmp_path / "notas", author="ana")
    book.add("Padaria Silva | cnpj: 11.222.333/0001-81, falar com a Ana")
    book.add("Mercado Sol | ligou ontem")
    reply = cl.command("Padaria Silva", book=book, cache_dir=tmp_path, opener=opener_for(SAMPLE))
    assert reply.startswith("*CNPJ anotado nas notas de Padaria Silva.*") and "PADARIA SILVA LTDA" in reply
    assert "não tem CNPJ anotado" in cl.command("Mercado Sol", book=book)
    assert "Não achei um cliente" in cl.command("Loja Nenhuma", book=book)
    assert cl.command("").startswith("Uso:")


def test_agent_command(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False, cnpj_lookup_url=""))
    assert "o dígito confere" in agent.invoke("/cnpj 11.222.333/0001-81")
