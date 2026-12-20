"""Diálogo de configurações (preferências não sensíveis)."""
from __future__ import annotations

import re
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core import auto_report, autostart, certificates, diagnostics, dictation, llm_config, ocr, phone_alerts, sefaz
from core.config import AppSettings, export_settings, import_settings
from core.db_profiles import DbProfile, find_profile, load_profiles, password_env_var, store_profiles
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
        tabs.addTab(self._appdb_tab(), "Banco do SupAux")
        tabs.addTab(self._email_tab(), "E-mail / Chamados")
        tabs.addTab(self._phone_tab(), "Celular")
        tabs.addTab(self._fiscal_tab(), "Fiscal")

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Salvar")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        export_btn = buttons.addButton("Exportar…", QDialogButtonBox.ButtonRole.ResetRole)
        export_btn.setToolTip("Salva as configurações da equipe num arquivo (sem senhas)")
        export_btn.clicked.connect(self.export_to_file)
        import_btn = buttons.addButton("Importar…", QDialogButtonBox.ButtonRole.ResetRole)
        import_btn.setToolTip("Aplica um arquivo exportado por outro analista")
        import_btn.clicked.connect(self.import_from_file)
        self._imported: AppSettings | None = None

        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(
            _hint("🔒 Senhas e chaves de API não são salvas aqui: configure-as no arquivo .env.")
        )
        layout.addWidget(buttons)
        # A aba mais alta (Banco de dados) define a altura mínima: nada fica espremido
        self.setMinimumHeight(self.sizeHint().height())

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
        self.clipboard_hotkey = QLineEdit(s.clipboard_hotkey)
        self.clipboard_hotkey.setToolTip("Copie um erro (Ctrl+C) e use este atalho para "
                                         "perguntar ao SupAux sobre ele")
        form.addRow("Perguntar sobre o texto copiado:", self.clipboard_hotkey)
        self.record_pause_hotkey = QLineEdit(s.record_pause_hotkey)
        self.record_pause_hotkey.setToolTip("Pausa e continua a gravação da tela sem abrir menus. "
                                            "Só vale enquanto grava; vazio = sem atalho")
        form.addRow("Pausar/continuar a gravação:", self.record_pause_hotkey)
        form.addRow(_hint("Formato: <ctrl>+<shift>+<space>, <ctrl>+<alt>+s, <cmd>+j …"))
        form.addRow(self.notifications)
        self.check_source_updates = QCheckBox("Avisar quando houver versão nova no GitHub "
                                              "(instalação pelo código-fonte)",
                                              checked=s.check_source_updates)
        form.addRow(self.check_source_updates)
        self.save_history = QCheckBox("Salvar histórico das conversas (banco do SupAux ou data/conversas)",
                                      checked=s.save_history)
        form.addRow(self.save_history)
        self.retention = QSpinBox(minimum=0, maximum=3650, value=s.history_retention_days,
                                  suffix=" dias", specialValueText="nunca")
        self.retention.setToolTip("LGPD: conversas mais antigas que isso são apagadas ao "
                                  "abrir o SupAux. 0 = nunca apagar.")
        form.addRow("Apagar conversas com mais de:", self.retention)
        self.goal = QSpinBox(minimum=0, maximum=480, value=s.attendance_goal_minutes, suffix=" min",
                             specialValueText="sem meta")
        self.goal.setToolTip("O /relatorio mostra quantos atendimentos ficaram dentro deste tempo; "
                             "um cliente pode ter prazo próprio com /prazo")
        form.addRow("Meta de tempo por atendimento:", self.goal)
        self.deadline_warn = QSpinBox(minimum=0, maximum=99, value=s.deadline_warn_percent, suffix=" %",
                                      specialValueText="não avisar")
        self.deadline_warn.setToolTip("Avisa (chat, bandeja e celular) quando o atendimento passa desta parte "
                                      "da meta ou do prazo próprio do cliente (/prazo), e quando estoura")
        form.addRow("Avisar perto do prazo em:", self.deadline_warn)
        self.hours_warn = QSpinBox(minimum=0, maximum=99, value=s.hours_warn_percent, suffix=" %",
                                   specialValueText="não avisar")
        self.hours_warn.setToolTip("Banco de horas (/horas): avisa (chat, bandeja e celular) quando o cliente passa "
                                   "desta parte das horas contratadas no mês, e quando estoura")
        form.addRow("Avisar banco de horas em:", self.hours_warn)
        self.visit_reminder = QSpinBox(minimum=0, maximum=1440, value=s.visit_reminder_minutes, suffix=" min",
                                       specialValueText="sem lembrete")
        self.visit_reminder.setToolTip("/visita: lembrete para quem agendou, este tempo antes da visita")
        form.addRow("Lembrete antes da visita:", self.visit_reminder)
        self.managed_system = QLineEdit(s.managed_system)
        self.managed_system.setPlaceholderText("NCA ADM")
        self.managed_system.setToolTip("/versao acompanha a versão deste sistema em cada cliente")
        form.addRow("Sistema dos clientes (/versao):", self.managed_system)
        self.satisfaction_survey = QCheckBox("Pedir nota de 1 a 5 ao cliente no /encerrar",
                                             checked=s.satisfaction_survey)
        self.satisfaction_survey.setToolTip("O /encerrar monta um texto pronto para mandar ao cliente; "
                                            "a resposta entra com /satisfacao <nota> [comentário]")
        form.addRow(self.satisfaction_survey)
        self.satisfaction_link = QLineEdit(s.satisfaction_link)
        self.satisfaction_link.setPlaceholderText("opcional: https://... (aceita {analista}, {cliente}, {atendimento})")
        self.satisfaction_link.setToolTip("Link do formulário de satisfação da empresa, colocado no texto do "
                                          "/encerrar. Deixe vazio para pedir a nota só pela conversa.")
        form.addRow("Link da pesquisa de satisfação:", self.satisfaction_link)
        self.rgconnect_domain = QLineEdit(s.rgconnect_domain)
        self.rgconnect_domain.setToolTip("O /acessar completa o nome da máquina com este domínio "
                                         "(caixa01 vira caixa01.rgconnect.internal). Vazio = usa o nome como está.")
        form.addRow("Domínio do RGConnect:", self.rgconnect_domain)
        self.rgconnect_panel = QLineEdit(s.rgconnect_panel_url)
        self.rgconnect_panel.setPlaceholderText("opcional: https://... (painel do RGConnect)")
        self.rgconnect_panel.setToolTip("Mostrado no /acessar, para conferir a máquina no painel")
        form.addRow("Painel do RGConnect:", self.rgconnect_panel)
        self.dictation_enabled = QCheckBox("Permitir ditar por voz pelo botão 🎤 do chat",
                                           checked=s.dictation_enabled)
        form.addRow(self.dictation_enabled)
        self.dictation_model = QLineEdit(s.dictation_model)
        self.dictation_model.setToolTip("Modelo de transcrição na IA configurada (OpenAI: whisper-1). "
                                        "Com a IA, o áudio é enviado para transcrição e apagado em seguida.")
        form.addRow("Modelo de transcrição (IA):", self.dictation_model)
        self.dictation_local = QLineEdit(s.dictation_local_model)
        self.dictation_local.setPlaceholderText("opcional: small (precisa do pacote faster-whisper)")
        self.dictation_local.setToolTip("Transcreve no próprio computador, sem internet; o áudio não sai da "
                                        "máquina. Tem preferência sobre a IA quando está disponível.")
        form.addRow("Ditado sem internet (modelo local):", self.dictation_local)
        form.addRow(self._check_row(dictation.check, "Testar ditado"))
        self.ocr_path = QLineEdit(s.ocr_tesseract_path)
        self.ocr_path.setPlaceholderText("automático (PATH ou C:\\Program Files\\Tesseract-OCR)")
        self.ocr_path.setToolTip("Opcional. Com o Tesseract OCR instalado, o SupAux lê o texto dos prints "
                                 "mesmo sem IA e busca na base. Deixe vazio para procurar sozinho.")
        form.addRow("Tesseract (ler prints sem IA):", self.ocr_path)
        form.addRow(self._check_row(ocr.check, "Testar OCR"))
        self.team_retention = QSpinBox(minimum=0, maximum=3650, value=s.team_retention_days,
                                       suffix=" dias", specialValueText="nunca")
        self.team_retention.setToolTip("Pasta da equipe: a auditoria das suas consultas e os "
                                       "itens já lidos da sua caixa, mais antigos que isso, são "
                                       "apagados ao abrir o SupAux. 0 = nunca. Costuma vir da "
                                       "configuração padrão da empresa.")
        form.addRow("Apagar dados da equipe com mais de:", self.team_retention)
        self.auto_reindex = QCheckBox("Atualizar a base sozinho quando a pasta de documentos mudar",
                                      checked=s.auto_reindex)
        form.addRow(self.auto_reindex)
        self.theme_combo = QComboBox()
        self.theme_combo.addItem("Escuro", "escuro")
        self.theme_combo.addItem("Claro", "claro")
        self.theme_combo.addItem("Automático (segue o Windows)", theme.AUTO)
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
        for key, label in llm_config.PROVIDERS.items():
            self.llm_provider.addItem(label, key)
        self.llm_provider.setCurrentIndex(max(0, self.llm_provider.findData(s.llm_provider)))
        self.llm_base_url = QLineEdit(s.llm_base_url)
        self.llm_base_url.setPlaceholderText("ex.: http://localhost:11434/v1 (Ollama)")
        self.llm_provider.currentIndexChanged.connect(self._update_provider_fields)
        self.llm_model = QLineEdit(s.llm_model)
        self.llm_temperature = QDoubleSpinBox(
            minimum=0.0, maximum=1.0, singleStep=0.1, value=s.llm_temperature
        )
        self.kb_dir = QLineEdit(s.knowledge_base_dir)
        self.embedding_model = QLineEdit(s.embedding_model)
        form.addRow("Provedor:", self.llm_provider)
        form.addRow("Endereço do servidor:", self.llm_base_url)
        self.base_url_hint = _hint("Ollama: http://localhost:11434/v1 · LM Studio: "
                                   "http://localhost:1234/v1. A chave é opcional (use o .env se "
                                   "o servidor pedir). Os dados não saem da sua rede.")
        form.addRow(self.base_url_hint)
        models_btn = QPushButton("Listar modelos…")
        models_btn.setToolTip("Pergunta ao servidor quais modelos estão disponíveis")
        models_btn.clicked.connect(self._pick_model)
        model_row = QWidget()
        model_layout = QHBoxLayout(model_row)
        model_layout.setContentsMargins(0, 0, 0, 0)
        model_layout.addWidget(self.llm_model, 1)
        model_layout.addWidget(models_btn)
        form.addRow("Modelo:", model_row)
        form.addRow("Temperatura:", self.llm_temperature)
        self.mask_personal_data = QCheckBox(
            "Mascarar dados pessoais enviados à IA (CPF, CNPJ, e-mail, telefone, cartão)",
            checked=s.mask_personal_data)
        form.addRow(self.mask_personal_data)
        form.addRow("Pasta da base de conhecimento:", self._folder_row(self.kb_dir))
        self.team_folder = QLineEdit(s.team_folder)
        self.team_folder.setPlaceholderText(r"opcional, ex.: \\servidor\suporte\supaux")
        form.addRow("Pasta compartilhada da equipe:", self._folder_row(self.team_folder))
        form.addRow(_hint("Consultas em <pasta>/consultas e modelos em <pasta>/modelos são somados "
                          "aos locais (se o nome repetir, vale o local)."))
        form.addRow("Modelo de embeddings:", self.embedding_model)
        form.addRow(_hint("A chave da OpenAI (OPENAI_API_KEY) é lida do arquivo .env."))
        form.addRow(self._check_row(diagnostics.check_openai, "Testar IA"))
        self._update_provider_fields()
        return w

    def _update_provider_fields(self) -> None:
        compatible = self.llm_provider.currentData() == "compativel"
        self.llm_base_url.setEnabled(compatible)
        self.base_url_hint.setVisible(compatible)

    def _pick_model(self) -> None:
        settings = self._form_settings()

        def done(result) -> None:
            ok, value = result if isinstance(result, tuple) else (False, str(result))
            if not ok:
                QMessageBox.warning(self, "Modelos disponíveis", value)
                return
            current = value.index(self.llm_model.text()) if self.llm_model.text() in value else 0
            name, chosen = QInputDialog.getItem(self, "Modelos disponíveis",
                                                "Escolha o modelo de conversa:", value, current,
                                                False)
            if chosen and name:
                self.llm_model.setText(name)

        run_in_background(lambda: diagnostics.list_models(settings), done, owner=self)

    def _db_tab(self) -> QWidget:
        s = self._settings
        w = QWidget()
        form = QFormLayout(w)
        # Perfis: o selecionado aqui é o que fica ativo ao salvar
        self._profiles = load_profiles(s)
        self._profile_index = max(0, next(
            (i for i, p in enumerate(self._profiles) if p.name == s.active_db_profile), 0))
        self.profile_combo = QComboBox()
        self.profile_combo.addItems([p.name for p in self._profiles])
        self.profile_combo.setCurrentIndex(self._profile_index)
        self.profile_combo.currentIndexChanged.connect(self._on_profile_changed)
        new_btn = QPushButton("Novo…")
        new_btn.clicked.connect(self._new_profile)
        self.delete_profile_btn = QPushButton("Excluir")
        self.delete_profile_btn.clicked.connect(self._delete_profile)
        profile_row = QHBoxLayout()
        profile_row.addWidget(self.profile_combo, 1)
        profile_row.addWidget(new_btn)
        profile_row.addWidget(self.delete_profile_btn)

        self.pg_host = QLineEdit()
        self.pg_port = QSpinBox(minimum=1, maximum=65535)
        self.pg_database = QLineEdit()
        self.pg_user = QLineEdit()
        self.pg_timeout = QSpinBox(minimum=500, maximum=120_000, singleStep=500, suffix=" ms")
        self.pg_max_rows = QSpinBox(minimum=1, maximum=10_000)
        self.password_hint = _hint("")
        form.addRow("Perfil (ativo):", profile_row)
        form.addRow("Host:", self.pg_host)
        form.addRow("Porta:", self.pg_port)
        form.addRow("Database:", self.pg_database)
        form.addRow("Usuário (read-only):", self.pg_user)
        form.addRow("Timeout por consulta:", self.pg_timeout)
        form.addRow("Máx. de linhas:", self.pg_max_rows)
        form.addRow(self.password_hint)
        form.addRow(_hint("Só SELECT é permitido (use um usuário com GRANT SELECT). "
                          "No chat: /banco lista e /banco <nome> troca o ativo."))
        form.addRow(self._check_row(diagnostics.check_postgres, "Testar conexão"))
        self._show_profile(self._profiles[self._profile_index])
        return w

    def _appdb_tab(self) -> QWidget:
        """PostgreSQL onde o SupAux guarda os próprios dados (separado do banco do cliente, acima)."""
        s = self._settings
        w = QWidget()
        form = QFormLayout(w)
        self.app_db_host = QLineEdit(s.app_db_host)
        self.app_db_host.setPlaceholderText("vazio = guardar em arquivos (pasta data)")
        self.app_db_port = QSpinBox(minimum=1, maximum=65535)
        self.app_db_port.setValue(s.app_db_port)
        self.app_db_name = QLineEdit(s.app_db_name)
        self.app_db_user = QLineEdit(s.app_db_user)
        self.app_db_schema = QLineEdit(s.app_db_schema)
        self.app_db_sslmode = QComboBox()
        for mode in ("disable", "prefer", "require", "verify-full"):
            self.app_db_sslmode.addItem(mode, mode)
        index = self.app_db_sslmode.findData(s.app_db_sslmode)
        self.app_db_sslmode.setCurrentIndex(index if index >= 0 else 1)
        form.addRow(_hint("Onde o SupAux guarda conversas, lembretes, notas, avaliações e uso. "
                          "Pode ser o servidor central da equipe. É um banco à parte do banco do cliente: "
                          "aqui o usuário precisa poder escrever, e a IA nunca tem acesso."))
        form.addRow("Host:", self.app_db_host)
        form.addRow("Porta:", self.app_db_port)
        form.addRow("Database:", self.app_db_name)
        form.addRow("Usuário:", self.app_db_user)
        form.addRow("Schema:", self.app_db_schema)
        form.addRow("SSL:", self.app_db_sslmode)
        form.addRow(_hint("Senha no .env: SUPAUX_APP_DB_PASSWORD. Os arquivos que já existem em data\\ "
                          "entram no banco sozinhos na primeira abertura (ou com /banco migrar). "
                          "Os documentos da base, modelos e roteiros continuam em arquivos."))
        form.addRow(self._check_row(diagnostics.check_appdb, "Testar conexão"))
        return w

    def _folder_row(self, line_edit: QLineEdit) -> QWidget:
        """Campo de pasta com botão Procurar…"""
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        browse = QPushButton("Procurar…")

        def pick() -> None:
            folder = QFileDialog.getExistingDirectory(self, "Escolher pasta", line_edit.text())
            if folder:
                line_edit.setText(folder)

        browse.clicked.connect(pick)
        layout.addWidget(line_edit, 1)
        layout.addWidget(browse)
        return row

    # ------------------------- perfis de banco --------------------------- #
    def _show_profile(self, p: DbProfile) -> None:
        self.pg_host.setText(p.host)
        self.pg_port.setValue(p.port)
        self.pg_database.setText(p.database)
        self.pg_user.setText(p.user)
        self.pg_timeout.setValue(p.statement_timeout_ms)
        self.pg_max_rows.setValue(p.max_rows)
        self.password_hint.setText(f"Senha no .env: {password_env_var(p.name)} "
                                   "(ou PG_PASSWORD para todos).")
        self.delete_profile_btn.setEnabled(len(self._profiles) > 1)

    def _store_fields(self) -> None:
        p = self._profiles[self._profile_index]
        p.host, p.port = self.pg_host.text().strip(), self.pg_port.value()
        p.database, p.user = self.pg_database.text().strip(), self.pg_user.text().strip()
        p.statement_timeout_ms, p.max_rows = self.pg_timeout.value(), self.pg_max_rows.value()

    def _on_profile_changed(self, index: int) -> None:
        if index < 0 or index == self._profile_index:
            return
        if self._profile_index >= 0:  # -1 = perfil acabou de ser excluído: nada a guardar
            self._store_fields()
        self._profile_index = index
        self._show_profile(self._profiles[index])

    def _new_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "Novo perfil de banco",
                                        "Nome (ex.: Produção, Homologação, Cliente X):")
        name = name.strip()
        if not ok or not name:
            return
        if find_profile(self._profiles, name):
            QMessageBox.warning(self, "Novo perfil", f"Já existe um perfil chamado \"{name}\".")
            return
        self._store_fields()
        base = self._profiles[self._profile_index]  # começa como cópia do atual
        self._profiles.append(DbProfile(name, base.host, base.port, base.database, base.user,
                                        base.statement_timeout_ms, base.max_rows))
        self.profile_combo.addItem(name)
        self.profile_combo.setCurrentIndex(len(self._profiles) - 1)

    def _delete_profile(self) -> None:
        if len(self._profiles) <= 1:
            return
        name = self._profiles[self._profile_index].name
        answer = QMessageBox.question(self, "Excluir perfil", f"Excluir o perfil \"{name}\"?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        index = self._profile_index
        del self._profiles[index]
        self._profile_index = -1  # evita gravar os campos no perfil removido
        self.profile_combo.removeItem(index)
        self._profile_index = self.profile_combo.currentIndex()
        self._show_profile(self._profiles[self._profile_index])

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
        form.addRow(_hint("Ex.: empresa.com, cliente.com.br. Todo envio pede confirmação, menos o "
                          "relatório mensal automático abaixo. "
                          "Usuário e senha SMTP ficam no .env (SMTP_USER / SMTP_PASSWORD)."))
        form.addRow(self._check_row(diagnostics.check_smtp, "Testar SMTP"))
        self.auto_report_channel = QComboBox()
        for key, label in auto_report.CHANNELS.items():
            self.auto_report_channel.addItem(label.capitalize(), key)
        self.auto_report_channel.setCurrentIndex(
            max(0, self.auto_report_channel.findData(auto_report.channel(s))))
        self.auto_report_to = QLineEdit(s.auto_report_to)
        self.auto_report_to.setPlaceholderText("vazio = destinatário padrão")
        form.addRow("Relatório mensal automático:", self.auto_report_channel)
        form.addRow("Enviar o relatório para:", self.auto_report_to)
        form.addRow(_hint("No dia 1, o /relatorio do mês que passou sai sozinho, sem pedir confirmação: "
                          "por e-mail (com a planilha anexada) e/ou um resumo no celular (aba Celular)."))
        self.ticket_url = QLineEdit(s.ticket_webhook_url)
        self.ticket_url.setPlaceholderText("opcional, ex.: https://chamados.empresa/api/novo")
        form.addRow("Sistema de chamados (webhook):", self.ticket_url)
        form.addRow(_hint("Usado pelo /chamado (sempre com confirmação). Token opcional em "
                          "TICKET_TOKEN no .env; formato do JSON em data/chamado_modelo.json."))
        return w

    def _phone_tab(self) -> QWidget:
        """Avisos no celular (Telegram e/ou WhatsApp): lembretes, monitores e recados da equipe."""
        s = self._settings
        w = QWidget()
        form = QFormLayout(w)
        form.addRow(_hint("Lembretes, monitores e recados da equipe também chegam no celular. "
                          "Nada é enviado durante o \"Não perturbe\". Com \"mascarar dados pessoais\" "
                          "ligado (IA / RAG), CPF, e-mail e telefone saem mascarados."))
        self.phone_telegram_chat = QLineEdit(s.phone_telegram_chat)
        self.phone_telegram_chat.setPlaceholderText("vazio = sem Telegram; ex.: 123456789")
        form.addRow("Telegram (id da conversa):", self.phone_telegram_chat)
        form.addRow(_hint(f"Crie um bot com o @BotFather, mande uma mensagem para ele e use o seu id "
                          f"(o @userinfobot mostra). Token do bot no .env: {phone_alerts.TELEGRAM_TOKEN_ENV}."))
        self.phone_whatsapp_provider = QComboBox()
        self.phone_whatsapp_provider.addItem("Desligado", "")
        for key in phone_alerts.WHATSAPP_PROVIDERS:
            self.phone_whatsapp_provider.addItem(phone_alerts.PROVIDER_LABELS[key], key)
        index = self.phone_whatsapp_provider.findData(s.phone_whatsapp_provider)
        self.phone_whatsapp_provider.setCurrentIndex(max(index, 0))
        self.phone_whatsapp_number = QLineEdit(s.phone_whatsapp_number)
        self.phone_whatsapp_number.setPlaceholderText("DDI + DDD + número, ex.: 5562999998888")
        self.phone_whatsapp_url = QLineEdit(s.phone_whatsapp_url)
        self.phone_whatsapp_url.setPlaceholderText("só Evolution API, ex.: https://evolution.empresa.com")
        self.phone_whatsapp_instance = QLineEdit(s.phone_whatsapp_instance)
        self.phone_whatsapp_instance.setPlaceholderText("só Evolution API")
        form.addRow("WhatsApp:", self.phone_whatsapp_provider)
        form.addRow("Número:", self.phone_whatsapp_number)
        form.addRow("Endereço da Evolution API:", self.phone_whatsapp_url)
        form.addRow("Instância:", self.phone_whatsapp_instance)
        form.addRow(_hint(f"Chave no .env: {phone_alerts.WHATSAPP_KEY_ENV}. A CallMeBot é grátis e só "
                          "envia para o seu próprio número (ative em callmebot.com); a Evolution API "
                          "é um servidor seu, com um WhatsApp conectado que envia."))
        events = set(s.phone_alert_events.split(","))
        self.phone_events = {}
        for key, label in phone_alerts.EVENTS.items():
            box = QCheckBox(f"Enviar {label}", checked=key in events)
            self.phone_events[key] = box
            form.addRow(box)
        form.addRow(self._check_row(phone_alerts.check, "Enviar teste"))
        self.business_hours = QLineEdit(s.business_hours)
        self.business_hours.setPlaceholderText("ex.: seg-sex 08:00-18:00; sab 08:00-12:00")
        form.addRow("Horário de atendimento:", self.business_hours)
        form.addRow(_hint("Fora desse horário, avisos de monitores e recados da equipe só vão para o celular de "
                          "quem está de plantão no dia (/plantao). Dia sem escala: todos recebem."))
        self.telegram_questions = QCheckBox("Responder perguntas pelo Telegram (só a base de conhecimento)",
                                            checked=s.telegram_questions)
        self.telegram_questions.setToolTip("O bot dos avisos responde perguntas usando a base de conhecimento. "
                                           "Nenhum comando roda pelo Telegram e nenhuma conversa é lida.")
        form.addRow(self.telegram_questions)
        self.telegram_store_down = QCheckBox("Abrir atendimento com avisos do RGConnect encaminhados ao bot",
                                             checked=s.telegram_store_down)
        self.telegram_store_down.setToolTip("Encaminhe para o bot o aviso de máquina ou rede offline do RGConnect: o "
                                            "SupAux abre um atendimento com o cliente das notas. Só dos chats "
                                            "autorizados; nenhum comando roda pelo Telegram.")
        form.addRow(self.telegram_store_down)
        self.telegram_allowed_chats = QLineEdit(s.telegram_allowed_chats)
        self.telegram_allowed_chats.setPlaceholderText("vazio = só o id do Telegram acima; ex.: 123456789, 987654321")
        form.addRow("Chats autorizados:", self.telegram_allowed_chats)
        form.addRow(_hint("Só esses ids recebem resposta. O SupAux precisa estar aberto neste computador e "
                          "confere as mensagens de minuto em minuto. /telegram mostra a situação."))
        return w

    def _fiscal_tab(self) -> QWidget:
        """SEFAZ (/sefaz)."""
        s = self._settings
        w = QWidget()
        form = QFormLayout(w)
        self.sefaz_uf = QLineEdit(s.sefaz_uf)
        self.sefaz_uf.setMaxLength(4)
        self.sefaz_uf.setPlaceholderText("GO")
        form.addRow("UF da SEFAZ:", self.sefaz_uf)
        self.sefaz_nfce_url = QLineEdit(s.sefaz_nfce_url)
        self.sefaz_nfce_url.setPlaceholderText("vazio = endereço conhecido (GO)")
        form.addRow("Serviço da NFC-e:", self.sefaz_nfce_url)
        self.sefaz_watch = QSpinBox(minimum=0, maximum=sefaz.MAX_WATCH_MIN, value=s.sefaz_watch_minutes,
                                    suffix=" min")
        self.sefaz_watch.setSpecialValueText("desligado")
        form.addRow("Vigiar a SEFAZ a cada:", self.sefaz_watch)
        form.addRow(_hint("O /sefaz mostra a NF-e pelo Portal Nacional da NF-e e confere se o servidor "
                          "da NFC-e responde (sem certificado digital, só isso é público). O vigia "
                          "avisa no chat e no celular quando cair ou voltar."))
        self.cert_alert_days = QLineEdit(s.cert_alert_days)
        self.cert_alert_days.setPlaceholderText("ex.: 30,7 (vazio = só no dia)")
        form.addRow("Avisar certificado antes (dias):", self.cert_alert_days)
        form.addRow(_hint("Validade anotada numa nota do cliente: /nota Cliente | certificado: vence "
                          "15/03/2027. O /certificados lista todos; o aviso vai para o chat e o celular."))
        self.cnpj_lookup_url = QLineEdit(s.cnpj_lookup_url)
        self.cnpj_lookup_url.setPlaceholderText("vazio = só confere o dígito, sem consultar")
        form.addRow("Consulta de CNPJ:", self.cnpj_lookup_url)
        form.addRow(_hint("O /cnpj manda só o CNPJ para esse serviço público, e só quando você usa o "
                          "comando ({cnpj} entra no lugar). CPF nunca é consultado."))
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
    def export_to_file(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Exportar configurações", "supaux_configuracoes.json", "JSON (*.json)")
        if not path:
            return
        try:
            count = export_settings(self.result_settings(), Path(path))
        except OSError as exc:
            QMessageBox.warning(self, "Exportar configurações", f"Não foi possível salvar: {exc}")
            return
        QMessageBox.information(
            self, "Exportar configurações",
            f"{count} configurações exportadas para:\n{path}\n\n"
            "Senhas e chaves não vão no arquivo: cada analista mantém as suas no .env. "
            "Atalhos, tema e fonte também ficam de fora (são pessoais).")

    def import_from_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Importar configurações", "", "JSON (*.json)")
        if not path:
            return
        try:
            new, changed = import_settings(Path(path), self.result_settings())
        except ValueError as exc:
            QMessageBox.warning(self, "Importar configurações", f"Arquivo inválido: {exc}")
            return
        if not changed:
            QMessageBox.information(self, "Importar configurações",
                                    "O arquivo tem as mesmas configurações que as atuais.")
            return
        answer = QMessageBox.question(
            self, "Importar configurações",
            f"Aplicar {len(changed)} configuração(ões) do arquivo?\n\n"
            + ", ".join(changed[:12]) + ("…" if len(changed) > 12 else "")
            + "\n\nAs senhas continuam as do seu .env.")
        if answer == QMessageBox.StandardButton.Yes:
            self._imported = new
            self.accept()

    def result_settings(self) -> AppSettings:
        if self._imported is not None:
            return self._imported
        settings = self._form_settings()
        # os campos pg_* passam a refletir o perfil selecionado, que vira o ativo
        self._store_fields()
        profiles = [DbProfile(**vars(p)) for p in self._profiles]  # cópia: não compartilha estado
        store_profiles(settings, profiles, self._profiles[self._profile_index].name)
        return settings

    def _form_settings(self) -> AppSettings:
        return AppSettings(
            hotkey=self.hotkey.text().strip() or AppSettings.hotkey,
            hotkey_enabled=self.hotkey_enabled.isChecked(),
            clipboard_hotkey=self.clipboard_hotkey.text().strip(),
            record_pause_hotkey=self.record_pause_hotkey.text().strip(),
            check_source_updates=self.check_source_updates.isChecked(),
            show_tray_notifications=self.notifications.isChecked(),
            save_history=self.save_history.isChecked(),
            history_retention_days=self.retention.value(),
            attendance_goal_minutes=self.goal.value(),
            deadline_warn_percent=self.deadline_warn.value(),
            hours_warn_percent=self.hours_warn.value(),
            visit_reminder_minutes=self.visit_reminder.value(),
            managed_system=self.managed_system.text().strip() or AppSettings.managed_system,
            satisfaction_survey=self.satisfaction_survey.isChecked(),
            satisfaction_link=self.satisfaction_link.text().strip(),
            rgconnect_domain=self.rgconnect_domain.text().strip().strip("."),
            rgconnect_panel_url=self.rgconnect_panel.text().strip(),
            dictation_enabled=self.dictation_enabled.isChecked(),
            dictation_model=self.dictation_model.text().strip() or "whisper-1",
            dictation_local_model=self.dictation_local.text().strip(),
            ocr_tesseract_path=self.ocr_path.text().strip().strip('"'),
            team_retention_days=self.team_retention.value(),
            auto_reindex=self.auto_reindex.isChecked(),
            theme=self.theme_combo.currentData(),
            font_size=self.font_size.value(),
            chat_on_top=self._settings.chat_on_top,  # alterado pelo 📌 do chat, não aqui
            llm_provider=self.llm_provider.currentData(),
            llm_base_url=self.llm_base_url.text().strip(),
            llm_model=self.llm_model.text().strip() or AppSettings.llm_model,
            llm_temperature=self.llm_temperature.value(),
            mask_personal_data=self.mask_personal_data.isChecked(),
            knowledge_base_dir=self.kb_dir.text().strip(),
            team_folder=self.team_folder.text().strip(),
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
            auto_report_channel=self.auto_report_channel.currentData() or "",
            auto_report_to=self.auto_report_to.text().strip(),
            ticket_webhook_url=self.ticket_url.text().strip(),
            email_allowed_domains=self.email_domains.text().strip(),
            app_db_host=self.app_db_host.text().strip(),
            app_db_port=self.app_db_port.value(),
            app_db_name=self.app_db_name.text().strip() or AppSettings.app_db_name,
            app_db_user=self.app_db_user.text().strip() or AppSettings.app_db_user,
            app_db_schema=self.app_db_schema.text().strip().lower() or AppSettings.app_db_schema,
            app_db_sslmode=self.app_db_sslmode.currentData(),
            phone_telegram_chat=self.phone_telegram_chat.text().strip(),
            telegram_questions=self.telegram_questions.isChecked(),
            telegram_store_down=self.telegram_store_down.isChecked(),
            telegram_allowed_chats=", ".join(c for c in re.split(r"[\s,;]+", self.telegram_allowed_chats.text())
                                             if c),
            phone_whatsapp_provider=self.phone_whatsapp_provider.currentData(),
            phone_whatsapp_number=self.phone_whatsapp_number.text().strip(),
            phone_whatsapp_url=self.phone_whatsapp_url.text().strip(),
            phone_whatsapp_instance=self.phone_whatsapp_instance.text().strip(),
            phone_alert_events=",".join(k for k, box in self.phone_events.items() if box.isChecked()),
            business_hours=self.business_hours.text().strip(),
            sefaz_uf=self.sefaz_uf.text().strip().upper() or AppSettings.sefaz_uf,
            sefaz_nfce_url=self.sefaz_nfce_url.text().strip(),
            sefaz_watch_minutes=(0 if not self.sefaz_watch.value()
                                 else max(sefaz.MIN_WATCH_MIN, self.sefaz_watch.value())),
            cert_alert_days=",".join(str(d) for d in certificates.thresholds(self.cert_alert_days.text())),
            cnpj_lookup_url=self.cnpj_lookup_url.text().strip(),
        )
