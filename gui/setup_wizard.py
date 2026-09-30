"""Assistente de primeiro uso: configura a chave da OpenAI sem editar o .env à mão.

Aparece ao iniciar quando não há chave (uma vez; depois fica no menu da bandeja).
A chave é gravada somente no arquivo .env local — nunca no QSettings/registro.
"""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core import diagnostics
from core.config import AppSettings
from core.envfile import get_env_value, mask_secret, set_env_value
from gui import theme
from gui.background import run_in_background

KEYS_URL = "https://platform.openai.com/api-keys"


class ApiKeyDialog(QDialog):
    def __init__(self, env_path: Path, settings: AppSettings,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.env_path = Path(env_path)
        self.settings = settings
        self.saved = False
        self.setWindowTitle("Configurar a IA - SupAux")
        self.setWindowIcon(theme.create_app_icon())
        self.setMinimumWidth(480)

        intro = QLabel(
            "<b>Conecte o SupAux à OpenAI</b><br><br>"
            "Com a chave, o SupAux responde com IA, consulta o banco e resume atendimentos. "
            "Sem ela, tudo continua funcionando em <i>modo offline</i> (busca na base e comandos).<br><br>"
            f"Crie ou copie sua chave em <a href='{KEYS_URL}'>{KEYS_URL}</a>. "
            "Ela fica salva só neste computador, no arquivo <code>.env</code>."
        )
        intro.setWordWrap(True)
        intro.setOpenExternalLinks(True)
        intro.setTextFormat(Qt.TextFormat.RichText)

        current = get_env_value(self.env_path, "OPENAI_API_KEY")
        self.key_input = QLineEdit()
        self.key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_input.setPlaceholderText(
            f"Chave atual: {mask_secret(current)} (deixe em branco para manter)"
            if current else "sk-...")
        self.show_btn = QPushButton("👁", toolTip="Mostrar/ocultar")
        self.show_btn.setCheckable(True)
        self.show_btn.toggled.connect(lambda on: self.key_input.setEchoMode(
            QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
        key_row = QHBoxLayout()
        key_row.addWidget(self.key_input, 1)
        key_row.addWidget(self.show_btn)

        self.result_label = QLabel(objectName="HintLabel")
        self.result_label.setWordWrap(True)

        self.test_btn = QPushButton("Testar")
        self.test_btn.clicked.connect(self._test)
        self.skip_btn = QPushButton("Usar sem IA")
        self.skip_btn.setToolTip("Continua em modo offline; dá para configurar depois pelo menu")
        self.skip_btn.clicked.connect(self.reject)
        self.save_btn = QPushButton("Salvar", objectName="SendButton")
        self.save_btn.clicked.connect(self._save)
        buttons = QHBoxLayout()
        buttons.addWidget(self.test_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.skip_btn)
        buttons.addWidget(self.save_btn)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addSpacing(6)
        layout.addWidget(QLabel("Chave da OpenAI (OPENAI_API_KEY):"))
        layout.addLayout(key_row)
        layout.addWidget(self.result_label)
        layout.addLayout(buttons)

    def _key(self) -> str:
        return self.key_input.text().strip()

    def _test(self) -> None:
        key = self._key() or get_env_value(self.env_path, "OPENAI_API_KEY")
        if not key:
            self._show_result(False, "Cole a chave antes de testar.")
            return
        self.test_btn.setEnabled(False)
        self._show_result(None, "Testando…")
        settings = self.settings
        run_in_background(lambda: diagnostics.check_openai(settings, key), self._tested, owner=self)

    def _tested(self, outcome) -> None:
        ok, msg = outcome if isinstance(outcome, tuple) else (False, f"Erro: {outcome}")
        self.test_btn.setEnabled(True)
        self._show_result(ok, msg)

    def _show_result(self, ok: bool | None, msg: str) -> None:
        color = theme.TEXT_MUTED if ok is None else theme.SUCCESS if ok else theme.ERROR
        self.result_label.setStyleSheet(f"color: {color};")
        self.result_label.setText(("" if ok is None else "✔ " if ok else "✖ ") + msg)

    def _save(self) -> None:
        key = self._key()
        if not key:
            if get_env_value(self.env_path, "OPENAI_API_KEY"):
                self.accept()  # manteve a chave atual
                return
            self._show_result(False, "Cole a chave ou clique em \"Usar sem IA\".")
            return
        if not key.startswith("sk-"):
            answer = QMessageBox.question(
                self, "Chave incomum",
                "Chaves da OpenAI normalmente começam com \"sk-\". Salvar mesmo assim?")
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            set_env_value(self.env_path, "OPENAI_API_KEY", key)
        except (OSError, ValueError) as exc:
            self._show_result(False, f"Não foi possível salvar no .env: {exc}")
            return
        self.saved = True
        self.accept()
