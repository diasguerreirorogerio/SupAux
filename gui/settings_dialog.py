"""Diálogo de configurações (preferências não sensíveis)."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core import autostart, diagnostics
from core.config import AppSettings
from gui import theme
from gui.background import run_in_background


def _hint(text: str) -> QLabel:
    label = QLabel(text, objectName="HintLabel")
    label.setWordWrap(True)
    return label


class SettingsDialog(QDialog):
    def __init__(self, settings: AppSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Configurações - SupAux")
        self.setWindowIcon(theme.create_app_icon())
        self.setMinimumWidth(460)
        self._settings = settings

        tabs = QTabWidget()
        tabs.addTab(self._general_tab(), "Geral")
        tabs.addTab(self._llm_tab(), "IA / RAG")
        tabs.addTab(self._db_tab(), "Banco de dados")
        tabs.addTab(self._email_tab(), "E-mail")

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Salvar")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(
            _hint("🔒 Senhas e chaves de API não são salvas aqui: configure-as no arquivo .env.")
        )
        layout.addWidget(buttons)

    # ------------------------------ abas --------------------------------- #
    def _general_tab(self) -> QWidget:
        s = self._settings
        w = QWidget()
        form = QFormLayout(w)
        self.hotkey_enabled = QCheckBox("Ativar atalho global", checked=s.hotkey_enabled)
        self.hotkey = QLineEdit(s.hotkey)
        self.notifications = QCheckBox(
            "Mostrar notificações na bandeja", checked=s.show_tray_notifications
        )
        form.addRow(self.hotkey_enabled)
        form.addRow("Atalho:", self.hotkey)
        form.addRow(_hint("Formato: <ctrl>+<shift>+<space>, <ctrl>+<alt>+s, <cmd>+j …"))
        form.addRow(self.notifications)
        self.save_history = QCheckBox("Salvar histórico das conversas (data/conversas)",
                                      checked=s.save_history)
        form.addRow(self.save_history)
        self.auto_reindex = QCheckBox("Atualizar a base sozinho quando a pasta de documentos mudar",
                                      checked=s.auto_reindex)
        form.addRow(self.auto_reindex)
        self.theme_combo = QComboBox()
        self.theme_combo.addItem("Escuro", "escuro")
        self.theme_combo.addItem("Claro", "claro")
        self.theme_combo.setCurrentIndex(max(0, self.theme_combo.findData(s.theme)))
        self.font_size = QSpinBox(minimum=theme.MIN_FONT_PT, maximum=theme.MAX_FONT_PT,
                                  value=s.font_size, suffix=" pt")
        form.addRow("Tema:", self.theme_combo)
        form.addRow("Tamanho da fonte:", self.font_size)
        form.addRow(_hint("No chat: Ctrl + / Ctrl − ajustam a fonte, Ctrl 0 volta ao padrão."))
        self.autostart = QCheckBox("Iniciar o SupAux junto com o sistema",
                                   checked=autostart.is_enabled())
        self.autostart.setEnabled(autostart.is_supported())
        form.addRow(self.autostart)
        return w

    def _llm_tab(self) -> QWidget:
        s = self._settings
        w = QWidget()
        form = QFormLayout(w)
        self.llm_provider = QComboBox()
        self.llm_provider.addItems(["openai"])
        self.llm_provider.setCurrentText(s.llm_provider)
        self.llm_model = QLineEdit(s.llm_model)
        self.llm_temperature = QDoubleSpinBox(
            minimum=0.0, maximum=1.0, singleStep=0.1, value=s.llm_temperature
        )
        self.kb_dir = QLineEdit(s.knowledge_base_dir)
        self.embedding_model = QLineEdit(s.embedding_model)
        form.addRow("Provedor:", self.llm_provider)
        form.addRow("Modelo:", self.llm_model)
        form.addRow("Temperatura:", self.llm_temperature)
        self.mask_personal_data = QCheckBox(
            "Mascarar dados pessoais enviados à IA (CPF, CNPJ, e-mail, telefone, cartão)",
            checked=s.mask_personal_data)
        form.addRow(self.mask_personal_data)
        form.addRow("Pasta da base de conhecimento:", self.kb_dir)
        form.addRow("Modelo de embeddings:", self.embedding_model)
        form.addRow(_hint("A chave da OpenAI (OPENAI_API_KEY) é lida do arquivo .env."))
        form.addRow(self._check_row(diagnostics.check_openai, "Testar OpenAI"))
        return w

    def _db_tab(self) -> QWidget:
        s = self._settings
        w = QWidget()
        form = QFormLayout(w)
        self.pg_host = QLineEdit(s.pg_host)
        self.pg_port = QSpinBox(minimum=1, maximum=65535, value=s.pg_port)
        self.pg_database = QLineEdit(s.pg_database)
        self.pg_user = QLineEdit(s.pg_user)
        self.pg_timeout = QSpinBox(minimum=500, maximum=120_000, singleStep=500,
                                   value=s.pg_statement_timeout_ms, suffix=" ms")
        self.pg_max_rows = QSpinBox(minimum=1, maximum=10_000, value=s.pg_max_rows)
        form.addRow("Host:", self.pg_host)
        form.addRow("Porta:", self.pg_port)
        form.addRow("Database:", self.pg_database)
        form.addRow("Usuário (read-only):", self.pg_user)
        form.addRow("Timeout por consulta:", self.pg_timeout)
        form.addRow("Máx. de linhas:", self.pg_max_rows)
        form.addRow(_hint("Apenas SELECT é permitido. Use um usuário com GRANT SELECT somente. "
                          "Senha no .env (PG_PASSWORD); PG_DSN no .env substitui estes campos."))
        form.addRow(self._check_row(diagnostics.check_postgres, "Testar conexão"))
        return w

    def _email_tab(self) -> QWidget:
        s = self._settings
        w = QWidget()
        form = QFormLayout(w)
        self.smtp_host = QLineEdit(s.smtp_host)
        self.smtp_port = QSpinBox(minimum=1, maximum=65535, value=s.smtp_port)
        self.smtp_tls = QCheckBox("Usar STARTTLS", checked=s.smtp_use_tls)
        self.smtp_from = QLineEdit(s.smtp_from)
        self.email_to = QLineEdit(s.email_default_to)
        self.email_domains = QLineEdit(s.email_allowed_domains)
        self.email_domains.setPlaceholderText("vazio = qualquer domínio")
        form.addRow("Servidor SMTP:", self.smtp_host)
        form.addRow("Porta:", self.smtp_port)
        form.addRow(self.smtp_tls)
        form.addRow("Remetente:", self.smtp_from)
        form.addRow("Destinatário padrão:", self.email_to)
        form.addRow("Domínios permitidos:", self.email_domains)
        form.addRow(_hint("Ex.: empresa.com, cliente.com.br. Todo envio pede confirmação. "
                          "Usuário e senha SMTP ficam no .env (SMTP_USER / SMTP_PASSWORD)."))
        form.addRow(self._check_row(diagnostics.check_smtp, "Testar SMTP"))
        return w

    # ------------------------- testes de conexão ------------------------- #
    def _check_row(self, check, label: str) -> QWidget:
        """Botão que testa a conexão com os valores ATUAIS do formulário (sem salvar)."""
        w = QWidget()
        row = QVBoxLayout(w)
        row.setContentsMargins(0, 6, 0, 0)
        row.setSpacing(6)
        top = QHBoxLayout()
        button = QPushButton(label)
        top.addWidget(button)
        top.addStretch(1)
        result = QLabel(objectName="HintLabel")
        result.setWordWrap(True)
        result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addLayout(top)
        row.addWidget(result)

        def done(outcome) -> None:
            ok, msg = outcome if isinstance(outcome, tuple) else (False, f"Erro: {outcome}")
            button.setEnabled(True)
            color = theme.ERROR if not ok else theme.WARNING if "⚠" in msg else theme.SUCCESS
            result.setStyleSheet(f"color: {color};")
            result.setText(("✔ " if ok else "✖ ") + msg)
            self.adjustSize()  # cresce para caber a mensagem

        def start() -> None:
            settings = self.result_settings()
            button.setEnabled(False)
            result.setStyleSheet("")
            result.setText("Testando…")
            run_in_background(lambda: check(settings), done, owner=w)

        button.clicked.connect(start)
        return w

    # ----------------------------- resultado ----------------------------- #
    def result_settings(self) -> AppSettings:
        return AppSettings(
            hotkey=self.hotkey.text().strip() or AppSettings.hotkey,
            hotkey_enabled=self.hotkey_enabled.isChecked(),
            show_tray_notifications=self.notifications.isChecked(),
            save_history=self.save_history.isChecked(),
            auto_reindex=self.auto_reindex.isChecked(),
            theme=self.theme_combo.currentData(),
            font_size=self.font_size.value(),
            llm_provider=self.llm_provider.currentText(),
            llm_model=self.llm_model.text().strip() or AppSettings.llm_model,
            llm_temperature=self.llm_temperature.value(),
            mask_personal_data=self.mask_personal_data.isChecked(),
            knowledge_base_dir=self.kb_dir.text().strip(),
            embedding_model=self.embedding_model.text().strip() or AppSettings.embedding_model,
            pg_host=self.pg_host.text().strip(),
            pg_port=self.pg_port.value(),
            pg_database=self.pg_database.text().strip(),
            pg_user=self.pg_user.text().strip(),
            pg_statement_timeout_ms=self.pg_timeout.value(),
            pg_max_rows=self.pg_max_rows.value(),
            smtp_host=self.smtp_host.text().strip(),
            smtp_port=self.smtp_port.value(),
            smtp_use_tls=self.smtp_tls.isChecked(),
            smtp_from=self.smtp_from.text().strip(),
            email_default_to=self.email_to.text().strip(),
            email_allowed_domains=self.email_domains.text().strip(),
        )
