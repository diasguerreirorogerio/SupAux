"""Instalação padronizada: pasta da equipe pelo .env, configuração padrão, /equipe e guia."""
import json
import sys
from pathlib import Path

import core.agent as agent_mod
from core import team
from core.config import APP_VERSION, AppSettings, export_settings

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import configurar_equipe  # noqa: E402


def publish_defaults(folder: Path, **values) -> Path:
    path = folder / team.DEFAULTS_FILE
    export_settings(AppSettings(**values), path)
    return path


# ------------------------------ bootstrap ------------------------------------ #
def test_env_team_folder_is_adopted(tmp_path):
    settings, notice = team.bootstrap(AppSettings(), {"SUPAUX_EQUIPE": str(tmp_path)})
    assert settings.team_folder == str(tmp_path) and "Pasta da equipe configurada" in notice
    configured = AppSettings(team_folder="\\\\outra\\pasta")  # já configurada: não troca
    settings, notice = team.bootstrap(configured, {"SUPAUX_EQUIPE": str(tmp_path)})
    assert settings.team_folder == "\\\\outra\\pasta" and notice == ""


def test_team_defaults_applied_once_and_again_when_changed(tmp_path):
    folder = str(tmp_path)
    publish_defaults(tmp_path, team_folder=folder, pg_host="srv-banco", pg_database="erp",
                     smtp_host="smtp.empresa", theme="claro")
    mine = AppSettings(team_folder=folder, theme="escuro", font_size=13)
    settings, notice = team.bootstrap(mine, {})
    assert settings.pg_host == "srv-banco" and settings.smtp_host == "smtp.empresa"
    assert settings.theme == "escuro" and settings.font_size == 13  # pessoal: intocado
    assert notice.startswith("⚙ Configurações padrão da equipe aplicadas")
    assert settings.team_defaults_hash

    settings.pg_host = "ajuste-local"  # mesmo arquivo: não reaplica
    again, notice = team.bootstrap(settings, {})
    assert again.pg_host == "ajuste-local" and notice == ""

    publish_defaults(tmp_path, team_folder=folder, pg_host="srv-novo", pg_database="erp")
    updated, notice = team.bootstrap(again, {})  # TI mudou o arquivo: reaplica
    assert updated.pg_host == "srv-novo" and "aplicadas" in notice


def test_env_folder_and_defaults_on_first_run(tmp_path):
    publish_defaults(tmp_path, pg_host="srv-banco")  # arquivo sem pasta da equipe dentro
    settings, notice = team.bootstrap(AppSettings(), {"SUPAUX_EQUIPE": str(tmp_path)})
    assert settings.team_folder == str(tmp_path) and settings.pg_host == "srv-banco"
    assert "Pasta da equipe configurada" in notice and "aplicadas" in notice


def test_invalid_defaults_file_warns(tmp_path):
    (tmp_path / team.DEFAULTS_FILE).write_text("{}", encoding="utf-8")
    settings, notice = team.bootstrap(AppSettings(team_folder=str(tmp_path)), {})
    assert "não foi aplicado" in notice and settings.team_defaults_hash == ""


def test_defaults_hash_is_local_state(tmp_path):
    path = publish_defaults(tmp_path)
    exported = json.loads(path.read_text(encoding="utf-8"))["configuracoes"]
    assert "team_defaults_hash" not in exported  # estado local: fora da exportação


# -------------------------------- /equipe ------------------------------------ #
def test_status_report(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPAUX_USUARIO", "maria")
    assert "não configurada" in team.status_report(AppSettings(), APP_VERSION)
    configurar_equipe.create_structure(tmp_path)
    (tmp_path / "consultas" / "a.sql").write_text("SELECT 1", encoding="utf-8")
    (tmp_path / "notas" / "padaria").mkdir()
    publish_defaults(tmp_path, pg_host="x")
    text = team.status_report(AppSettings(team_folder=str(tmp_path)), APP_VERSION)
    assert "**Analista:** `maria`" in text and "✅ acessível" in text
    assert "1 consulta(s)" in text and "1 cliente(s) com notas" in text
    assert "ainda não aplicada" in text and "(atual)" in text
    missing = team.status_report(AppSettings(team_folder=str(tmp_path / "nao")), APP_VERSION)
    assert "inacessível" in missing


def test_equipe_command(workdir, no_openai_key):
    agent = agent_mod.build_agent(AppSettings(save_history=False))
    assert agent.invoke("/equipe").startswith("## 👥 Uso em equipe")
    assert "/equipe" in [c[0] for c in agent.completion_catalog().commands]


# ------------------------- configurar_equipe.py ------------------------------ #
def test_configure_writes_env(tmp_path, capsys, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("OPENAI_API_KEY=sk-x\n", encoding="utf-8")
    folder = tmp_path / "equipe teste"
    folder.mkdir()
    publish_defaults(folder)
    assert configurar_equipe.main([str(folder)], env_path=env) == 0
    content = env.read_text(encoding="utf-8")
    assert f"SUPAUX_EQUIPE={folder}" in content and "OPENAI_API_KEY=sk-x" in content
    out = capsys.readouterr().out
    assert "serao aplicadas" in out
    out.encode("ascii")  # console do Windows: só ASCII
    assert configurar_equipe.main([str(tmp_path / "sumiu")], env_path=env) == 0
    assert "nao esta acessivel" in capsys.readouterr().out


def test_create_structure(tmp_path, capsys):
    target = tmp_path / "SupAux"
    assert configurar_equipe.main([str(target), "--criar"]) == 0
    for sub in configurar_equipe.SUBFOLDERS:
        assert (target / sub).is_dir()
    readme = (target / "LEIA-ME.txt").read_text(encoding="utf-8")
    assert "configuracao_padrao.json" in readme and "versao.txt" in readme
    readme.encode("ascii")
    assert configurar_equipe.main([str(target), "--criar"]) == 0
    assert "ja existia" in capsys.readouterr().out.splitlines()[-1]


# ----------------------------- instalador e docs ----------------------------- #
def test_installer_accepts_team_option():
    raw = (ROOT / "instalar.bat").read_bytes()
    raw.decode("ascii")
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")  # CRLF
    text = raw.decode("ascii")
    assert '"/equipe"' in text and "configurar_equipe.py" in text


def test_tray_checks_team_version(workdir):
    from gui import tray_app

    folder = workdir / "equipe"
    folder.mkdir()
    shown = []
    stub = type("Stub", (), {})()
    stub.settings = AppSettings(team_folder=str(folder))
    stub.chat = type("C", (), {"add_message": lambda self, t, r: shown.append(t)})()
    stub.notify = lambda msg: shown.append(msg)
    stub._version_notified = ""
    tray_app.TrayApp.check_team_version(stub)
    assert shown == []
    major = int(APP_VERSION.split(".")[0]) + 1
    (folder / "versao.txt").write_text(f"{major}.0.0\n", encoding="utf-8")
    tray_app.TrayApp.check_team_version(stub)
    tray_app.TrayApp.check_team_version(stub)  # o mesmo aviso não repete
    assert len(shown) == 2 and f"Versão {major}.0.0" in shown[0]


def test_deployment_guide():
    guide = (ROOT / "docs" / "IMPLANTACAO.md").read_text(encoding="utf-8")
    for needle in ("configurar_equipe.py", "--criar", "instalar.bat /sem-pausa /equipe",
                   "configuracao_padrao.json", "versao.txt", "SUPAUX_EQUIPE",
                   "pg_read_all_stats", "/equipe"):
        assert needle in guide, needle
    assert "docs/IMPLANTACAO.md" in (ROOT / "README.md").read_text(encoding="utf-8")
