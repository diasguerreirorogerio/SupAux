import os

import pytest

from core.config import AppSettings
from core.envfile import get_env_value, mask_secret, set_env_value


@pytest.fixture(autouse=True)
def keep_environment(monkeypatch):
    # set_env_value também define os.environ; o monkeypatch desfaz ao fim do teste
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def test_set_env_value_preserves_comments_and_other_keys(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# comentário\nPG_PASSWORD=x\nOPENAI_API_KEY=\nSMTP_USER=a\n", encoding="utf-8")
    set_env_value(env, "OPENAI_API_KEY", "sk-nova")
    assert env.read_text(encoding="utf-8") == (
        "# comentário\nPG_PASSWORD=x\nOPENAI_API_KEY=sk-nova\nSMTP_USER=a\n")
    assert os.environ["OPENAI_API_KEY"] == "sk-nova"  # vale sem reiniciar
    assert get_env_value(env, "OPENAI_API_KEY") == "sk-nova"


def test_set_env_value_creates_from_example_and_appends(tmp_path):
    (tmp_path / ".env.example").write_text("# exemplo\nPG_PASSWORD=\n", encoding="utf-8")
    env = tmp_path / ".env"
    set_env_value(env, "OPENAI_API_KEY", "sk-1")
    assert env.read_text(encoding="utf-8") == "# exemplo\nPG_PASSWORD=\nOPENAI_API_KEY=sk-1\n"


def test_set_env_value_rejects_line_breaks(tmp_path):
    with pytest.raises(ValueError):
        set_env_value(tmp_path / ".env", "OPENAI_API_KEY", "sk-1\nOUTRA=2")


def test_mask_secret_never_reveals_the_key():
    assert mask_secret("sk-proj-abcdefghijklmnop1234") == "sk-…1234"
    assert mask_secret("") == "" and mask_secret("curta") == "…"


def test_check_openai_uses_the_key_typed_in_the_wizard(monkeypatch):
    import openai

    from core import diagnostics

    used = {}

    class FakeClient:
        def __init__(self, api_key=None, **kw):
            used["key"] = api_key
            self.chat = type("C", (), {"completions": type("X", (), {
                "create": staticmethod(lambda **k: None)})})()
            self.embeddings = type("E", (), {"create": staticmethod(lambda **k: None)})()

    monkeypatch.setattr(openai, "OpenAI", FakeClient)
    ok, msg = diagnostics.check_openai(AppSettings(), "sk-digitada")
    assert ok and used["key"] == "sk-digitada"
    assert diagnostics.check_openai(AppSettings())[0] is False  # sem chave em lugar nenhum


# ------------------------------- assistente -------------------------------- #
PyQt6 = pytest.importorskip("PyQt6.QtWidgets")


@pytest.fixture(scope="module")
def app():
    from PyQt6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_wizard_saves_key_to_env(app, tmp_path):
    from gui.setup_wizard import ApiKeyDialog

    env = tmp_path / ".env"
    dialog = ApiKeyDialog(env, AppSettings())
    dialog.key_input.setText("  sk-teste-123  ")
    dialog.save_btn.click()
    assert dialog.saved and dialog.result() == dialog.DialogCode.Accepted
    assert get_env_value(env, "OPENAI_API_KEY") == "sk-teste-123"


def test_wizard_requires_a_key_or_skip(app, tmp_path):
    from gui.setup_wizard import ApiKeyDialog

    dialog = ApiKeyDialog(tmp_path / ".env", AppSettings())
    dialog.save_btn.click()
    assert not dialog.saved and "Usar sem IA" in dialog.result_label.text()
    dialog.skip_btn.click()
    assert not dialog.saved and not (tmp_path / ".env").exists()


def test_wizard_keeps_existing_key_when_left_blank(app, tmp_path):
    from gui.setup_wizard import ApiKeyDialog

    env = tmp_path / ".env"
    env.write_text("OPENAI_API_KEY=sk-antiga-abcdef\n", encoding="utf-8")
    dialog = ApiKeyDialog(env, AppSettings())
    assert "sk-…cdef" in dialog.key_input.placeholderText()  # mostra mascarada
    assert "sk-antiga" not in dialog.key_input.placeholderText()
    dialog.save_btn.click()
    assert dialog.result() == dialog.DialogCode.Accepted and not dialog.saved
    assert get_env_value(env, "OPENAI_API_KEY") == "sk-antiga-abcdef"
