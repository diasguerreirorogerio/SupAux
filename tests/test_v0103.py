"""v0.103.0: versão do NCA ADM por cliente (/versao) e quem está abaixo da referência."""
from datetime import datetime

import pytest

import core.agent as agent_mod
from core import client_versions as cv
from core.config import AppSettings
from core.notes import NoteBook

NOW = datetime(2026, 12, 18, 10)


@pytest.fixture
def ctx(tmp_path):
    book = NoteBook(tmp_path / "notas", author="ana")
    book.add("Padaria Silva | versão do NCA ADM: 4.2.15", now=datetime(2026, 12, 1, 8))
    book.add("Mercado Sol | nca adm 4.3.0", now=datetime(2026, 12, 1, 8, 1))
    book.add("Loja Norte | versão: 4.10.2", now=datetime(2026, 12, 1, 8, 2))
    book.add("Padaria Silva | atualizou para versão 4.2.20", now=datetime(2026, 12, 2, 8))
    book.add("Loja Sem | ligou ontem às 10h", now=datetime(2026, 12, 2, 8, 1))
    return book, cv.Reference(local=tmp_path / "ref.json")


@pytest.mark.parametrize("text, expected", [
    ("versão do NCA ADM: 4.2.15", "4.2.15"), ("NCA ADM 4.3", "4.3"), ("versao: v5.0.1b", "5.0.1b"),
    ("ligou às 10h", ""), ("certificado: vence 15/03/2027", ""), ("pedido 4.2", ""),
])
def test_parse_note(text, expected):
    assert cv.parse_note(text) == expected


def test_version_order():
    assert cv.version_key("4.10.2") > cv.version_key("4.9.9") > cv.version_key("4.2.20")
    assert cv.version_key("5.0.1b") > cv.version_key("5.0.1")


def test_list_without_and_with_reference(ctx):
    book, ref = ctx
    listing = cv.command("", book, ref, "ana", now=NOW)
    assert "sem referência definida" in listing and "Loja Sem" not in listing
    assert listing.index("Padaria Silva") < listing.index("Mercado Sol") < listing.index("Loja Norte")
    assert "| Padaria Silva | 4.2.20 |" in listing  # a nota mais nova vale
    assert "2 cliente(s) desatualizado(s)" not in cv.command("referencia 4.3.0", book, ref, "ana", now=NOW)
    reply = cv.command("", book, ref, "ana", now=NOW)
    assert "1 desatualizado(s), referência 4.3.0" in reply and "🔴 desatualizado (referência 4.3.0)" in reply
    assert "🟣 mais nova que a referência" in reply and "🟢 em dia" in reply
    old = cv.command("desatualizados", book, ref, "ana", now=NOW)
    assert "Padaria Silva" in old and "Mercado Sol" not in old
    assert "definida por ana em 18/12/2026" in cv.command("referencia", book, ref, "ana", now=NOW)


def test_set_and_show(ctx):
    book, ref = ctx
    cv.command("referencia 4.3.0", book, ref, "ana", now=NOW)
    assert "🏷 **Padaria Silva**: NCA ADM 4.3.0 anotado (🟢 em dia)" == cv.command("padaria silva 4.3.0", book, ref, "ana")
    assert "Padaria Silva**: NCA ADM 4.3.0, em dia" in cv.command("Padaria Silva", book, ref, "ana")
    assert "não tem a versão" in cv.command("Loja Sem", book, ref, "ana")
    assert "não parece uma versão" in cv.command("referencia abc", book, ref, "ana")
    assert "Todos os 3" in cv.command("desatualizados", book, ref, "ana")


def test_other_system_name(ctx):
    book, ref = ctx
    book.add("Padaria Silva | versão do Outro ERP: 2.0")
    assert cv.client_version(book, "Padaria Silva", "Outro ERP").version == "2.0"
    assert "Outro ERP 2.0" in cv.command("Padaria Silva", book, ref, "ana", system="Outro ERP")


def test_client_line(ctx):
    book, ref = ctx
    assert cv.client_line(book, "Padaria Silva", "4.3.0") == \
        "🔴 **NCA ADM:** versão 4.2.20, desatualizado (referência 4.3.0)."
    assert cv.client_line(book, "Loja Sem", "4.3.0") == ""


def test_app_db_reference(app_db):
    ref = cv.Reference(db=app_db)
    ref.save("4.3.0", "maria", NOW)
    assert cv.Reference(db=app_db).load()["versao"] == "4.3.0"


def test_agent(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent.invoke("/versao referencia 4.3.0")
    assert "desatualizado" in agent.invoke("/versao Padaria Silva 4.1.0")
    assert "🔴 **NCA ADM:** versão 4.1.0" in agent.invoke("/cliente Padaria Silva")
