"""Manual do usuário: página com as telas, /manual, menu da bandeja e gerador das telas."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import core.agent as agent_mod
from core import manual
from core.config import AppSettings

ROOT = Path(__file__).resolve().parents[1]
MANUAL = ROOT / "docs" / "manual" / "index.html"
SCENES = ["01_bandeja", "02_chat_inicio", "03_pergunta", "04_autocompletar", "05_sql_resultado",
          "06_explicar_sql", "07_saude_banco", "08_onde_esta", "09_consultas_executadas",
          "10_resumo", "11_ajuda", "12_confirmar_email", "13_confirmar_chamado",
          "14_config_geral", "15_config_ia", "16_config_banco", "17_config_email",
          "18_chave_ia", "19_tema_claro", "20_painel_equipe", "21_recebidos"]


def test_manual_images_exist_and_are_all_used():
    html = MANUAL.read_text(encoding="utf-8")
    used = re.findall(r'src="img/([^"]+)\.png"', html)
    assert sorted(set(used)) == SCENES
    for name in SCENES:
        assert (ROOT / "docs" / "manual" / "img" / f"{name}.png").stat().st_size > 2000, name
    assert re.findall(r'<img [^>]*alt="[^"]+"', html).__len__() == len(used)  # acessibilidade


def test_manual_only_mentions_real_commands(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    known = set(agent.command_names())
    mentioned = set(re.findall(r"<code>(/[a-z?-]+)", MANUAL.read_text(encoding="utf-8")))
    mentioned -= {"/ro", "/sl"}  # exemplos: digitação incompleta e atalho criado pelo usuário
    assert mentioned and not (mentioned - known), mentioned - known


def test_manual_covers_every_help_command():
    from core.help import TOPICS

    text = re.sub(r"<[^>]+>", " ", MANUAL.read_text(encoding="utf-8"))
    mentioned = set(re.findall(r"(/[a-z?-]+)", text))
    missing = [u.split()[0] for _, _, items in TOPICS for u, _ in items
               if u.split()[0] not in mentioned]
    assert not missing, f"comandos da /ajuda sem menção no manual: {missing}"


def test_manual_table_of_contents_matches_chapters():
    html = MANUAL.read_text(encoding="utf-8")
    chapters = re.findall(r'<h2 id="([^"]+)"><span class="num">(\d+)</span>', html)
    assert [int(n) for _, n in chapters] == list(range(1, len(chapters) + 1))
    toc = re.findall(r'<li><a href="#([^"]+)">', html.split("</ol>")[0])
    assert toc == [i for i, _ in chapters]
    for anchor in re.findall(r'href="#([^"]+)"', html):
        assert f'id="{anchor}"' in html, anchor


def test_manual_command(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert "não encontrado" in agent.invoke("/manual")
    target = workdir / "docs" / "manual"
    target.mkdir(parents=True)
    (target / "index.html").write_text("<html></html>", encoding="utf-8")
    reply = agent.invoke("/manual")
    assert reply.startswith("📘 [Abrir o manual do usuário](file:") and "index.html" in reply
    assert "/manual" in [c[0] for c in agent.completion_catalog().commands]


def test_tray_menu_has_manual_and_opens_it(workdir, monkeypatch):
    from PyQt6.QtWidgets import QApplication

    from gui import tray_app

    app = QApplication.instance() or QApplication([])
    opened, messages = [], []
    monkeypatch.setattr(tray_app.QDesktopServices, "openUrl", lambda url: opened.append(url))
    stub = type("Stub", (), {})()
    stub.chat = type("Chat", (), {"show_and_raise": lambda self: None,
                                   "add_message": lambda self, t, r: messages.append(t)})()
    tray_app.TrayApp.open_manual(stub)
    assert opened == [] and "não encontrado" in messages[0]
    (workdir / "docs" / "manual").mkdir(parents=True)
    (workdir / "docs" / "manual" / "index.html").write_text("x", encoding="utf-8")
    tray_app.TrayApp.open_manual(stub)
    assert opened[0].toLocalFile().endswith("index.html")
    assert app is not None
    source = (ROOT / "gui" / "tray_app.py").read_text(encoding="utf-8")
    assert 'QAction("Manual do usuário", menu)' in source


def test_exe_build_ships_manual():
    assert '"docs" / "manual"' in (ROOT / "scripts" / "build_exe.py").read_text(encoding="utf-8")


def test_manual_path_helper(workdir):
    assert manual.manual_path() is None


@pytest.mark.skipif(sys.platform == "darwin", reason="sem plataforma offscreen garantida")
def test_screenshot_generator_runs(tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "gerar_manual.py"),
                           "--saida", str(tmp_path)], cwd=ROOT, env=env, timeout=300,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert sorted(p.stem for p in tmp_path.glob("*.png")) == SCENES
