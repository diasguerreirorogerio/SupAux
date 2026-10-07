"""Termos de uso e Política de privacidade: modelo editável, gerado no site e barrando a venda enquanto houver pendência."""
import re
from pathlib import Path

import pytest

from core import license as lic
from scripts import gerar_site as site_gen
from scripts import verificar_venda as vv

ROOT = Path(__file__).resolve().parents[1]
LEGAL = ROOT / "docs" / "legal"


def text(name):
    return (LEGAL / f"{name}.md").read_text(encoding="utf-8")


# ---------------------------------- conversor ---------------------------------- #
def test_markdown_subset_renders_headings_lists_quotes_bold_and_code():
    html = site_gen.markdown_to_html("# Título\n\n> aviso **forte**\n\nTexto com `código`\ncontinua.\n\n## Seção\n\n- um\n- **dois**\n")
    assert "<h1>Título</h1>" in html and "<h2>Seção</h2>" in html
    assert "<blockquote>aviso <strong>forte</strong></blockquote>" in html
    assert "<p>Texto com <code>código</code> continua.</p>" in html
    assert "<ul><li>um</li><li><strong>dois</strong></li></ul>" in html


def test_markdown_never_lets_raw_html_through():
    html = site_gen.markdown_to_html('Olá <script>alert(1)</script> e <img src=x onerror=alert(1)>\n\n- <b onclick="x()">item</b>')
    assert "<script>" not in html and "<img" not in html and "<b " not in html
    assert "&lt;script&gt;" in html


def test_only_the_exact_company_span_survives_and_marks_are_highlighted():
    kept = site_gen.markdown_to_html('Somos <span data-empresa="cnpj">[DEFINIR: CNPJ]</span>.')
    assert '<span data-empresa="cnpj"><mark class="definir">[DEFINIR: CNPJ]</mark></span>' in kept
    evil = site_gen.markdown_to_html('<span data-empresa="x" onclick="evil()">a</span>')
    assert "<span" not in evil and "&lt;span" in evil  # com atributo extra, o HTML não passa: vira texto


# ----------------------------------- páginas ----------------------------------- #
def test_pages_exist_in_the_site_and_are_linked_from_every_footer():
    for path in ("/termos/", "/privacidade/"):
        assert path in site_gen.PAGES and (ROOT / "site" / path.strip("/") / "index.html").is_file()
    for path in site_gen.PAGES:
        html = site_gen.render(path)
        assert 'href="/termos/"' in html and 'href="/privacidade/"' in html, path


def test_site_is_up_to_date_with_the_legal_sources():
    assert site_gen.build(check=True) == []


def test_script_fills_company_data_as_plain_text():
    js = (ROOT / "site" / "app.js").read_text(encoding="utf-8")
    assert "data-empresa" in js and "textContent" in js and "innerHTML" not in js
    cfg = (ROOT / "site" / "config.js").read_text(encoding="utf-8")
    for key in ("razaoSocial", "cnpj", "encarregado"):
        assert key in cfg


# --------------------- o texto diz o mesmo que o código faz --------------------- #
def test_legal_text_matches_the_numbers_in_the_code():
    from servidor_licencas.portal import SESSION_HOURS
    from servidor_licencas.store import SEAT_WINDOW_DAYS

    privacy, terms = text("privacidade"), text("termos")
    assert f"vale por {SESSION_HOURS} horas" in privacy
    assert f"nos últimos {SEAT_WINDOW_DAYS} dias" in terms
    assert f"O teste dura {lic.TRIAL_DAYS} dias" in terms
    assert f"{lic.GRACE_DAYS} dias de tolerância" in terms


def test_privacy_text_does_not_claim_what_the_system_does_not_do():
    privacy = text("privacidade")
    assert "nunca vê nem guarda dados de cartão" in privacy
    assert "hash" in privacy and "mascarar" in privacy
    for promise in ("fazemos cópias", "criptografia de ponta a ponta", "certificação ISO"):
        assert promise not in privacy  # decisões e práticas da empresa ficam como [DEFINIR]


# ------------------------------ barreira de venda ------------------------------ #
def test_the_shipped_template_blocks_the_sale():
    results = vv.check_legal()
    assert {name: state for state, name, _ in results} == {
        "termos de uso": vv.FAIL, "política de privacidade": vv.FAIL, "identificação da empresa": vv.FAIL}
    assert all("pendência" in d or "faltam" in d for _, _, d in results)
    assert len(re.findall(r"\[DEFINIR", text("termos"))) >= 5  # há decisões jurídicas reais em aberto


def finished(tmp_path, pending=""):
    site, legal = tmp_path / "site", tmp_path / "legal"
    legal.mkdir()
    for name in ("termos", "privacidade"):
        (legal / f"{name}.md").write_text(f"# Texto\n\nrevisado {pending}\n", encoding="utf-8")
        (site / name).mkdir(parents=True)
        (site / name / "index.html").write_text("<h1>Texto</h1>", encoding="utf-8")
    (site / "config.js").write_text('x = {empresa: {razaoSocial: "Acme", cnpj: "1", encarregado: "d@a.com"}};',
                                    encoding="utf-8")
    return site, legal


def test_reviewed_texts_with_the_company_filled_pass(tmp_path):
    site, legal = finished(tmp_path)
    assert [s for s, _, _ in vv.check_legal(site, legal)] == ["ok", "ok", "ok"]


@pytest.mark.parametrize("pending", ["[DEFINIR: prazo]", "MODELO para revisão jurídica"])
def test_any_leftover_marker_blocks(tmp_path, pending):
    site, legal = finished(tmp_path, pending)
    states = {name: state for state, name, _ in vv.check_legal(site, legal)}
    assert states["termos de uso"] == vv.FAIL and states["política de privacidade"] == vv.FAIL


def test_stale_site_missing_source_and_partial_company_block(tmp_path):
    site, legal = finished(tmp_path)
    (site / "termos" / "index.html").write_text('<mark class="definir">x</mark>', encoding="utf-8")
    results = {name: (state, d) for state, name, d in vv.check_legal(site, legal)}
    assert results["termos de uso"][0] == vv.FAIL and "gerar_site.py" in results["termos de uso"][1]
    (legal / "privacidade.md").unlink()
    assert "ausente" in vv.check_legal(site, legal)[1][2]
    (site / "config.js").write_text('x = {empresa: {razaoSocial: "Acme", cnpj: "", encarregado: ""}};', encoding="utf-8")
    company = vv.check_legal(site, legal)[-1]
    assert company[0] == vv.FAIL and "cnpj" in company[2] and "encarregado" in company[2]


def test_run_includes_the_legal_check_and_main_fails_with_the_template(monkeypatch, capsys):
    for name in ("LICENCAS_CHAVE_PRIVADA", "LICENCAS_TOKEN_ADMIN"):
        monkeypatch.delenv(name, raising=False)
    assert vv.main([]) == 1
    out = capsys.readouterr().out
    assert "termos de uso" in out and "política de privacidade" in out and "identificação da empresa" in out


def test_guide_and_docs_describe_the_legal_pages():
    guide = (ROOT / "docs" / "COLOCAR_A_VENDA.md").read_text(encoding="utf-8")
    for needle in ("docs/legal", "[DEFINIR", "gerar_site.py", "advogado"):
        assert needle in guide, needle
    assert "docs/legal" in (ROOT / "README.md").read_text(encoding="utf-8")
