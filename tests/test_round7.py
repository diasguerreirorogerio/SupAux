"""Tema claro/escuro e zoom, reindexação automática e /historico."""
import os
import time

import pytest

import core.agent as agent_mod
from core.config import AppSettings
from core.history import history_report


# --------------------------------- tema ------------------------------------ #
def test_both_themes_build_complete_stylesheets():
    from gui import theme

    for name, palette in theme.THEMES.items():
        css = theme.build_stylesheet(palette, 12)
        assert "{p[" not in css and "{font_pt" not in css  # nada sem substituir
        assert palette["BG"] in css and palette["ERROR_BG"] in css and "font-size: 12pt" in css
        assert set(palette) == set(theme.DARK), f"paleta {name} incompleta"


@pytest.fixture(scope="module")
def app():
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_apply_theme_sets_link_color_and_clamps_font(app):
    from PyQt6.QtGui import QPalette

    from gui import theme

    theme.apply_theme(app, "claro", 99)
    assert f"font-size: {theme.MAX_FONT_PT}pt" in app.styleSheet()
    assert app.palette().color(QPalette.ColorRole.Link).name() == theme.LIGHT["LINK"]
    theme.apply_theme(app, "inexistente", 1)  # tema desconhecido cai no escuro
    assert theme.DARK["BG"] in app.styleSheet()
    assert f"font-size: {theme.MIN_FONT_PT}pt" in app.styleSheet()
    theme.apply_theme(app)


def test_settings_dialog_keeps_theme_and_font(app):
    from gui.settings_dialog import SettingsDialog

    settings = AppSettings(theme="claro", font_size=13, auto_reindex=False)
    dialog = SettingsDialog(settings)
    assert dialog.result_settings() == _with_profiles(settings)
    dialog.deleteLater()


# --------------------------- reindexação automática ------------------------ #
def test_folder_signature_detects_add_change_and_remove(tmp_path):
    pytest.importorskip("PyQt6.QtWidgets")
    from gui.tray_app import _folder_signature

    doc = tmp_path / "a.md"
    doc.write_text("um", encoding="utf-8")
    first = _folder_signature(tmp_path)
    assert _folder_signature(tmp_path) == first  # nada mudou
    (tmp_path / "b.txt").write_text("dois", encoding="utf-8")
    added = _folder_signature(tmp_path)
    assert added != first
    time.sleep(0.01)
    doc.write_text("um alterado", encoding="utf-8")
    assert _folder_signature(tmp_path) != added
    os.remove(doc)
    assert len(_folder_signature(tmp_path)) == 1
    assert _folder_signature(tmp_path / "nao_existe") == frozenset()


def test_refresh_knowledge_base_only_reports_changes(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    agent.warmup()
    assert agent.refresh_knowledge_base() is None  # nada mudou: sem aviso
    (workdir / "data/knowledge_base/novo.md").write_text("Procedimento de backup.",
                                                        encoding="utf-8")
    notice = agent.refresh_knowledge_base()
    assert "atualizada automaticamente" in notice and "1 novo(s)" in notice
    assert agent.kb.search("backup")[0].chunk.source == "novo.md"


# -------------------------------- /historico -------------------------------- #
def _conversation(folder, stamp, question, answer="resposta"):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{stamp}.md"
    path.write_text(f"# Atendimento\n\n### Usuário — 01/10/2026 10:00:00\n\n{question}\n\n"
                    f"### SupAux — 01/10/2026 10:00:05\n\n{answer}\n\n", encoding="utf-8")
    return path


def test_history_lists_recent_first_with_links(tmp_path):
    _conversation(tmp_path, "2026-09-01_100000", "erro 1045 no login")
    _conversation(tmp_path, "2026-09-02_100000", "nota fiscal | rejeitada")
    report = history_report(tmp_path)
    assert report.index("02/09/2026") < report.index("01/09/2026")
    assert "](file://" in report and "nota fiscal \\| rejeitada" in report


def test_history_search_ignores_accents_and_case(tmp_path):
    _conversation(tmp_path, "2026-09-01_100000", "Problema na IMPRESSÃO fiscal")
    _conversation(tmp_path, "2026-09-02_100000", "erro de login")
    report = history_report(tmp_path, "impressao")
    assert "01/09/2026" in report and "02/09/2026" not in report
    assert "IMPRESSÃO" in report  # trecho com o termo encontrado
    assert "Nenhuma conversa anterior menciona" in history_report(tmp_path, "xyz")


def test_history_excludes_current_conversation_and_handles_empty(tmp_path):
    current = _conversation(tmp_path, "2026-09-03_100000", "conversa atual")
    assert "Nenhuma conversa anterior" in history_report(tmp_path, current=current)
    assert "Nenhuma conversa anterior" in history_report(tmp_path / "vazio")


def test_history_command(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings())
    agent.invoke("pergunta sobre licença")  # abre o arquivo da conversa atual
    agent.reset()
    agent.invoke("/ajuda")
    report = agent.invoke("/historico licença")
    assert "pergunta sobre licença" in report and "](file://" in report
    # as duas conversas (mesmo segundo) ficaram em arquivos separados
    assert len(list((workdir / "data" / "conversas").glob("*.md"))) == 2


def _with_profiles(settings):
    """O diálogo sempre grava a lista de perfis (mesmo com um só): normaliza o esperado."""
    import dataclasses

    from core.db_profiles import load_profiles, store_profiles

    expected = dataclasses.replace(settings)
    store_profiles(expected, load_profiles(settings), settings.active_db_profile)
    return expected
