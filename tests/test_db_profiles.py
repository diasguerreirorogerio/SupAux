import pytest

import core.agent as agent_mod
from core.config import AppSettings
from core.db_profiles import (
    DbProfile,
    find_profile,
    load_profiles,
    password_env_var,
    store_profiles,
)
from tools.database_tools import DbConfig


@pytest.fixture
def saved(monkeypatch):
    """Evita gravar no QSettings real da máquina; registra as gravações."""
    calls = []
    monkeypatch.setattr(AppSettings, "save", lambda self: calls.append(self.active_db_profile))
    return calls


def two_profiles() -> AppSettings:
    s = AppSettings()
    store_profiles(s, [DbProfile("Produção", "prod.local", 5432, "erp", "leitor"),
                       DbProfile("Homologação", "homolog.local", 5433, "erp_h", "leitor_h")],
                   "Produção")
    return s


@pytest.mark.parametrize("name, var", [
    ("Produção", "PG_PASSWORD_PRODUCAO"), ("Homologação 2", "PG_PASSWORD_HOMOLOGACAO_2"),
    ("cliente-x", "PG_PASSWORD_CLIENTE_X"), ("", "PG_PASSWORD"), ("***", "PG_PASSWORD"),
])
def test_password_env_var(name, var):
    assert password_env_var(name) == var


def test_without_profiles_the_current_config_becomes_the_default_profile():
    s = AppSettings(pg_host="db.local", pg_database="suporte")
    profiles = load_profiles(s)
    assert [(p.name, p.host, p.database) for p in profiles] == [("Padrão", "db.local", "suporte")]


def test_corrupted_json_falls_back_to_current_config():
    s = AppSettings(pg_host="db.local", db_profiles_json="{quebrado")
    assert load_profiles(s)[0].host == "db.local"


def test_store_profiles_mirrors_active_profile_into_pg_fields():
    s = two_profiles()
    assert (s.pg_host, s.pg_database, s.active_db_profile) == ("prod.local", "erp", "Produção")
    store_profiles(s, load_profiles(s), "homologacao")  # sem acento/maiúsculas também vale
    assert (s.pg_host, s.pg_port, s.active_db_profile) == ("homolog.local", 5433, "Homologação")
    assert find_profile(load_profiles(s), "PRODUCAO").host == "prod.local"


def test_each_profile_uses_its_own_password(monkeypatch):
    s = two_profiles()
    monkeypatch.setenv("PG_PASSWORD", "geral")
    monkeypatch.delenv("PG_PASSWORD_PRODUCAO", raising=False)
    assert DbConfig.from_settings(s).password() == "geral"  # sem senha própria: a geral
    monkeypatch.setenv("PG_PASSWORD_PRODUCAO", "senha-prod")
    assert DbConfig.from_settings(s).password() == "senha-prod"
    # configuração antiga, sem perfis: continua usando PG_PASSWORD
    assert DbConfig("h", 1, "d", "u").password() == "geral"


def test_banco_command_lists_and_switches(workdir, no_openai_key, saved):
    agent = agent_mod.build_agent(two_profiles())
    listing = agent.invoke("/banco")
    assert "**Produção** ✅" in listing and "PG_PASSWORD_HOMOLOGACAO" in listing
    reply = agent.invoke("/banco homologacao")
    assert "Banco ativo: **Homologação**" in reply
    assert (agent.db_cfg.host, agent.db_cfg.port) == ("homolog.local", 5433)
    assert agent.db_cfg.password_env == "PG_PASSWORD_HOMOLOGACAO"
    assert saved == ["Homologação"]  # escolha persistida
    assert "Homologação" in agent.invoke("/status")
    assert "não encontrado" in agent.invoke("/banco teste")


# ------------------------------ diálogo ------------------------------------ #
@pytest.fixture(scope="module")
def app():
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_settings_dialog_edits_creates_and_deletes_profiles(app, monkeypatch):
    from PyQt6.QtWidgets import QInputDialog, QMessageBox

    from gui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(two_profiles())
    assert dialog.profile_combo.currentText() == "Produção"
    dialog.pg_host.setText("prod-novo.local")          # edita o perfil atual
    dialog.profile_combo.setCurrentIndex(1)            # troca: guarda a edição
    assert dialog.pg_host.text() == "homolog.local"
    assert "PG_PASSWORD_HOMOLOGACAO" in dialog.password_hint.text()

    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Cliente X", True))
    dialog._new_profile()                              # cópia do atual (Homologação)
    assert dialog.profile_combo.currentText() == "Cliente X"
    dialog.pg_database.setText("cliente_x")

    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    dialog.profile_combo.setCurrentIndex(1)
    dialog._delete_profile()                           # remove Homologação
    result = dialog.result_settings()
    names = [p.name for p in load_profiles(result)]
    assert names == ["Produção", "Cliente X"]
    assert find_profile(load_profiles(result), "Produção").host == "prod-novo.local"
    assert find_profile(load_profiles(result), "Cliente X").database == "cliente_x"
    assert result.active_db_profile == dialog.profile_combo.currentText()
    dialog.deleteLater()


def test_cannot_delete_last_profile_or_duplicate_name(app, monkeypatch):
    from PyQt6.QtWidgets import QInputDialog, QMessageBox

    from gui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(AppSettings())
    assert not dialog.delete_profile_btn.isEnabled()
    warned = []
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("padrão", True))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))
    dialog._new_profile()
    assert warned and dialog.profile_combo.count() == 1
    dialog.deleteLater()
