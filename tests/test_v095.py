"""v0.95.0: /rejeicao, tabela offline dos códigos da SEFAZ, completada pela equipe."""
import core.agent as agent_mod
from core import nfe_xml, sefaz_rejections as rej
from core.config import AppSettings
from tests.nfe_sample import nfe_xml as sample


def test_table_is_consistent():
    codes = [c for c, _, _ in rej._TABLE]
    assert len(codes) == len(set(codes)), "código repetido na tabela"
    assert all(len(c) == 3 and c.isdigit() for c in codes)
    assert all(c in rej.builtin() for c in rej.COMMON)
    assert all(fix for _, _, fix in rej._TABLE)


def test_lookup_and_command():
    reply = rej.command("539")
    assert reply.startswith("⛔ **539: Duplicidade de NF-e com diferença na chave de acesso**")
    assert "não reenvie com chave nova" in reply and "xMotivo" in reply
    assert rej.command("Rejeição 204").startswith("⛔ **204")
    assert rej.command("100").startswith("✅ **100")
    assert "não está na tabela" in rej.command("123") and "rejeicoes.txt" in rej.command("123")


def test_list_and_search():
    listing = rej.command("")
    assert "| 539 |" in listing and "| 704 |" in listing
    found = rej.command("certificado vencida")
    assert "| 281 |" in found and "| 291 |" in found
    assert rej.command("troco").startswith("⛔ **869")
    assert "Nenhum código" in rej.command("abacaxi")


def test_team_file_adds_and_overrides(tmp_path):
    team = tmp_path / "rejeicoes.txt"
    team.write_text("# comentário\n539 | Duplicidade (texto da equipe) | Chame o fiscal\n"
                    "777 | Código novo | Faça X\nlinha ruim\n12 | curto | x\n", encoding="utf-8")
    local = tmp_path / "local.txt"
    local.write_text("777 | Código novo local | Faça Y\n", encoding="utf-8")
    files = [team, None, local, tmp_path / "nao_existe.txt"]
    assert rej.lookup("539", files).fix == "Chame o fiscal"
    assert rej.lookup("777", files).fix == "Faça Y"
    assert "(de local.txt)" in rej.command("777", files)
    assert rej.lookup("12", files) is None


def test_mentioned_code():
    assert rej.mentioned_code("o cliente diz que deu rejeição 539 na nota") == "539"
    assert rej.mentioned_code("Rejeicao: 704") == "704"
    assert rej.mentioned_code("cStat 225") == "225"
    assert rej.mentioned_code("o pedido 539 atrasou") == ""


def test_xml_brings_the_fix():
    info = nfe_xml.parse(nfe_xml.load(sample(status="539", reason="Duplicidade")))
    assert any("não reenvie com chave nova" in f.text for f in info.findings)
    info = nfe_xml.parse(nfe_xml.load(sample(status="123", reason="Outra")))
    assert any("`/rejeicao 123`" in f.text for f in info.findings)


def test_agent_command_and_offline_answer(workdir, no_openai_key):
    (workdir / "data").mkdir(exist_ok=True)
    (workdir / "data" / "rejeicoes.txt").write_text("888 | Código da casa | Ligue para o suporte N2\n", encoding="utf-8")
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "**888: Código da casa**" in agent.invoke("/rejeicao 888")
    answer = agent.invoke("deu rejeição 704 na NFC-e do cliente")
    assert "**704: NFC-e com data e hora de emissão atrasada**" in answer
