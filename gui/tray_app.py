"""Ícone na bandeja do sistema (QSystemTrayIcon) e seu menu de contexto."""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from PyQt6.QtCore import QObject, QSettings, QStandardPaths, Qt, QTimer, QUrl, pyqtSlot
from PyQt6.QtGui import QAction, QDesktopServices
from PyQt6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QInputDialog, QMenu, QMessageBox, QSystemTrayIcon,
)

from core import appdb, autostart, handoff, llm_config, manual, on_call, phone_alerts, team, updater
from core.export import EXPORT_DIR
from core.recordings import RECORDINGS_DIR
from core import reminders as reminders_mod
from core.reminders import ReminderStore
from core.backup import create_backup
from core.problem_report import create_problem_report
from core.solutions import save_solution
from core.agent import SupportAgent, build_agent
from core.config import APP_DISPLAY_NAME, APP_NAME, APP_VERSION, ORG_NAME, AppSettings
from gui import theme
from gui.background import run_in_background
from gui.chat_window import ChatWindow
from gui.hotkey import GlobalHotkey, pretty_hotkey
from gui.settings_dialog import SettingsDialog
from gui.setup_wizard import ApiKeyDialog
from rag.ingestion import import_files

log = logging.getLogger(__name__)

ONBOARDING_KEY = "onboarding/api_key_offered"
KB_POLL_INTERVAL_MS = 15_000
REMINDER_POLL_INTERVAL_MS = 20_000
MONITOR_POLL_INTERVAL_MS = 60_000
INBOX_POLL_INTERVAL_MS = 60_000  # caixa de entrada da equipe (/passar, /lembrar-para)
VERSION_POLL_INTERVAL_MS = 4 * 60 * 60 * 1000  # versao.txt da pasta da equipe
INPUT_HISTORY_FILE = Path("data/historico_campo.json")
MAX_CLIPBOARD_CHARS = 4000


def _folder_signature(folder: Path) -> frozenset:
    """(caminho, tamanho, mtime) de cada arquivo: muda ao adicionar/alterar/remover."""
    items = []
    try:
        for path in folder.rglob("*"):
            if path.is_file() and not path.name.startswith("."):
                st = path.stat()
                items.append((str(path), st.st_size, st.st_mtime_ns))
    except OSError:
        pass  # pasta sumiu/sem acesso: tratada como vazia
    return frozenset(items)


def log_dir() -> Path:
    return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))


def _open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve())))



def _on_call_allows(owner, event: str) -> bool:
    """Fora do horário de atendimento, só quem está de plantão recebe (escala lida a cada 5 min)."""
    now = datetime.now()
    hours = getattr(owner.settings, "business_hours", "")
    if event in on_call.PERSONAL_EVENTS or on_call.within_hours(now, hours):
        return True
    cached = getattr(owner, "_on_call_cache", None)
    if cached is None or time.monotonic() - cached[0] > 300:
        folder = owner.settings.team_folder.strip()
        try:
            schedule = on_call.Store(appdb.current(), Path(folder) if folder else None).load()
        except Exception:  # noqa: BLE001 - escala ilegível: todos recebem, como antes
            schedule = on_call.Schedule()
        cached = (time.monotonic(), schedule)
        owner._on_call_cache = cached
    return on_call.phone_allowed(event, now, hours, cached[1], team.user_name())

class TrayApp(QObject):
    """Controlador da aplicação em segundo plano."""

    def __init__(self, app: QApplication, agent: SupportAgent,
                 env_path: Path = Path(".env")) -> None:
        super().__init__(app)
        self.app = app
        self.env_path = env_path
        self.settings = AppSettings.load()
        self._settings_dialog: SettingsDialog | None = None
        self._hide_hint_shown = False

        self.chat = ChatWindow(agent)
        self.chat.hidden_to_tray.connect(self._on_hidden_to_tray)
        self.chat.settings_requested.connect(self.open_settings)
        self.chat.files_dropped.connect(self.import_documents)
        self.chat.response_ready_hidden.connect(self._on_response_while_hidden)
        self.chat.zoom_requested.connect(self.zoom)
        self.chat.save_solution_requested.connect(self.save_solution)
        self._apply_input_history()
        self.chat.email_answer_requested.connect(self.email_answer)
        self.chat.set_on_top(self.settings.chat_on_top)
        self.chat.on_top_changed.connect(self._save_on_top)
        self._online: bool | None = None  # status refletido no ícone da bandeja
        self._dnd_until: datetime | None = None  # "Não perturbe": segura os avisos até lá
        self._dnd_missed = 0
        self._phone_held = 0  # avisos para o celular segurados pelo "Não perturbe"
        self._phone_error_shown = False  # falha do celular aparece no chat uma vez por sessão

        # Reindexação automática: compara uma "assinatura" barata da pasta
        # (caminho, tamanho, data) periodicamente; a reindexação em si roda no worker.
        self._kb_signature = self._kb_folders_signature()
        self._kb_timer = QTimer(self, interval=KB_POLL_INTERVAL_MS)
        self._kb_timer.timeout.connect(self._check_knowledge_base)
        self._kb_timer.start()

        # Lembretes (/lembrar): gravados pelo agente em data/lembretes.json
        self.reminders = ReminderStore()
        self._reminder_timer = QTimer(self, interval=REMINDER_POLL_INTERVAL_MS)
        self._reminder_timer.timeout.connect(self.check_reminders)
        self._reminder_timer.start()
        QTimer.singleShot(3000, self.check_reminders)  # os que venceram com o app fechado

        # Monitores (/monitorar): o worker do chat roda as consultas vencidas
        self.chat.alert_raised.connect(self._on_monitor_alert)
        self._monitor_timer = QTimer(self, interval=MONITOR_POLL_INTERVAL_MS)
        self._monitor_timer.timeout.connect(self.chat.check_monitors)
        self._monitor_timer.start()

        # Caixa de entrada da equipe: lembretes de colegas viram lembretes locais
        self._inbox_notified: set[str] = set()
        self._inbox_timer = QTimer(self, interval=INBOX_POLL_INTERVAL_MS)
        self._inbox_timer.timeout.connect(self.check_team_inbox)
        self._inbox_timer.start()

        # Versão nova publicada pela TI na pasta da equipe (versao.txt): avisa uma vez
        folder = self.settings.team_folder.strip()  # o aviso de abertura já sai pelo agente
        self._version_notified = team.newer_version(Path(folder), APP_VERSION) if folder else ""
        self._version_timer = QTimer(self, interval=VERSION_POLL_INTERVAL_MS)
        self._version_timer.timeout.connect(self.check_team_version)
        self._version_timer.start()

        # Tema automático: acompanha a troca de claro/escuro no Windows com o app aberto
        app.styleHints().colorSchemeChanged.connect(self._on_color_scheme_changed)

        self.tray = QSystemTrayIcon(theme.create_app_icon(), self)
        self.tray.activated.connect(self._on_activated)
        self.tray.messageClicked.connect(self.chat.show_and_raise)
        self.menu = self._build_menu()  # manter referência (evita coleta pelo GC)
        self.tray.setContextMenu(self.menu)
        self._status_text = ""
        self.chat.online_changed.connect(self._on_online_changed)
        self._on_online_changed(self.chat._online, self.chat._status_text)

        self.hotkey = GlobalHotkey(self)
        self.hotkey.activated.connect(self.chat.toggle_visibility)
        self.clip_hotkey = GlobalHotkey(self)
        self.clip_hotkey.activated.connect(self.ask_about_clipboard)
        self.pause_hotkey = GlobalHotkey(self)  # vale só enquanto grava (não briga com outros apps)
        self.pause_hotkey.activated.connect(self.chat.toggle_recording_pause)
        self._apply_hotkey()

    # ------------------------------ setup -------------------------------- #
    def _build_menu(self) -> QMenu:
        menu = QMenu()
        self.open_action = QAction("Abrir Chat", menu)
        font = self.open_action.font()
        font.setBold(True)  # ação padrão (duplo clique) em negrito, como no Windows
        self.open_action.setFont(font)
        self.open_action.triggered.connect(self.chat.show_and_raise)

        ask_clip_action = QAction("Perguntar sobre o texto copiado", menu)
        ask_clip_action.triggered.connect(self.ask_about_clipboard)

        reindex_action = QAction("Reindexar base de conhecimento", menu)
        reindex_action.triggered.connect(self.chat.reindex)

        settings_action = QAction("Configurações", menu)
        settings_action.triggered.connect(self.open_settings)

        api_key_action = QAction("Configurar chave da OpenAI…", menu)
        api_key_action.triggered.connect(self.open_api_key_dialog)

        folders = QMenu("Abrir pasta", menu)
        folders.addAction("Documentos da base de conhecimento",
                          lambda: _open_folder(Path(self.settings.knowledge_base_dir)))
        folders.addAction("Consultas salvas", lambda: _open_folder(Path("data/consultas")))
        folders.addAction("Modelos de resposta", lambda: _open_folder(Path("data/modelos")))
        folders.addAction("Roteiros de diagnóstico", lambda: _open_folder(Path("data/roteiros")))
        folders.addAction("Exportações (planilhas)", lambda: _open_folder(EXPORT_DIR))
        folders.addAction("Histórico de conversas", lambda: _open_folder(Path("data/conversas")))
        folders.addAction("Gravações da tela", lambda: _open_folder(RECORDINGS_DIR))
        folders.addAction("Logs", lambda: _open_folder(log_dir()))
        self.team_folder_action = folders.addAction(
            "Pasta da equipe", lambda: _open_folder(Path(self.settings.team_folder.strip())))
        folders.aboutToShow.connect(
            lambda: self.team_folder_action.setVisible(bool(self.settings.team_folder.strip())))
        self.team_folder_action.setVisible(bool(self.settings.team_folder.strip()))

        self.privacy_action = QAction("Ocultar dados pessoais na tela", menu, checkable=True)
        self.privacy_action.setToolTip("Para compartilhar a tela: CPF, e-mail e telefone mascarados")
        self.privacy_action.toggled.connect(self.chat.set_privacy)
        self.chat.privacy_changed.connect(self._sync_privacy_action)

        capture_action = QAction("Capturar área da tela…", menu)
        capture_action.triggered.connect(self.chat.capture_screen)

        self.record_action = QAction("Gravar a tela", menu)
        self.record_action.triggered.connect(self.chat.toggle_recording)
        self.chat.recording_changed.connect(self._on_recording_changed)
        self.chat.recording_notice.connect(self._on_recording_notice)
        self.record_window_action = QAction("Gravar só uma janela…", menu)
        self.record_window_action.triggered.connect(self.chat.start_window_recording)
        self.pause_record_action = QAction("Pausar gravação", menu)
        self.pause_record_action.triggered.connect(self.chat.toggle_recording_pause)
        self.pause_record_action.setVisible(False)  # só enquanto grava
        self.chat.recording_paused.connect(self._on_recording_paused)

        log_action = QAction("Analisar arquivo de log…", menu)
        log_action.triggered.connect(self.pick_log_file)

        backup_action = QAction("Fazer backup dos dados…", menu)
        backup_action.triggered.connect(self.make_backup)

        report_action = QAction("Relatar problema do SupAux…", menu)
        report_action.triggered.connect(self.report_problem)

        manual_action = QAction("Manual do usuário", menu)
        manual_action.triggered.connect(self.open_manual)

        about_action = QAction("Sobre o SupAux", menu)
        about_action.triggered.connect(self.show_about)

        quit_action = QAction("Sair", menu)
        quit_action.triggered.connect(self.quit)

        # Atualização baixada e conferida (/atualizar): aparece só quando há uma pronta
        self.install_update_action = QAction("Instalar atualização e reiniciar", menu)
        self.install_update_action.triggered.connect(self.install_update)
        self.install_update_action.setVisible(False)
        menu.aboutToShow.connect(self._refresh_update_action)

        menu.addAction(self.open_action)
        menu.addAction(ask_clip_action)
        menu.addAction(capture_action)
        menu.addAction(self.record_action)
        menu.addAction(self.record_window_action)
        menu.addAction(self.pause_record_action)
        menu.addAction(log_action)
        menu.addAction(reindex_action)
        menu.addMenu(folders)
        menu.addMenu(self._build_dnd_menu(menu))
        menu.addAction(self.privacy_action)
        menu.addSeparator()
        menu.addAction(settings_action)
        menu.addAction(api_key_action)
        menu.addAction(backup_action)
        menu.addAction(report_action)
        menu.addAction(manual_action)
        menu.addAction(about_action)
        menu.addSeparator()
        menu.addAction(self.install_update_action)
        menu.addAction(quit_action)
        self._folders_menu = folders  # referência: submenus sem pai Python são coletados
        return menu

    def _build_dnd_menu(self, parent: QMenu) -> QMenu:
        self.dnd_menu = QMenu("Não perturbe", parent)
        now = datetime.now
        self.dnd_menu.addAction("Por 30 minutos",
                                lambda: self.set_do_not_disturb(now() + timedelta(minutes=30)))
        self.dnd_menu.addAction("Por 1 hora",
                                lambda: self.set_do_not_disturb(now() + timedelta(hours=1)))
        self.dnd_menu.addAction("Até amanhã às 8h", lambda: self.set_do_not_disturb(
            (now() + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)))
        self.dnd_menu.addSeparator()
        self.dnd_off_action = self.dnd_menu.addAction("Desativar",
                                                      lambda: self.set_do_not_disturb(None))
        self.dnd_off_action.setEnabled(False)
        return self.dnd_menu

    def set_do_not_disturb(self, until: datetime | None) -> None:
        """Liga (até `until`) ou desliga o Não perturbe. Avisos continuam indo para o chat."""
        self._dnd_until = until
        if until is None:
            missed, self._dnd_missed = self._dnd_missed, 0
            held, self._phone_held = self._phone_held, 0
            if held:
                self._send_to_phone(f"Não perturbe terminou: {held} aviso(s) esperando no chat.")
            if missed and self.tray.isVisible():
                self.tray.showMessage(
                    "SupAux", f"Não perturbe terminou: {missed} aviso(s) esperando no chat.",
                    QSystemTrayIcon.MessageIcon.Information, 8000)
        label = f"Não perturbe (até {until:%d/%m %H:%M})" if until else "Não perturbe"
        self.dnd_menu.setTitle(label)
        self.dnd_off_action.setEnabled(until is not None)
        self._update_tooltip()

    def do_not_disturb(self) -> bool:
        """True enquanto o Não perturbe vale; encerra sozinho quando o prazo passa."""
        if self._dnd_until is not None and datetime.now() >= self._dnd_until:
            self.set_do_not_disturb(None)
        return self._dnd_until is not None

    def _apply_hotkey(self) -> None:
        self.hotkey.unregister()
        self.clip_hotkey.unregister()
        if self.settings.hotkey_enabled:
            self.hotkey.register(self.settings.hotkey)
            clip = self.settings.clipboard_hotkey.strip()
            if clip and clip != self.settings.hotkey:  # vazio = sem atalho do texto copiado
                self.clip_hotkey.register(clip)
        self._update_tooltip()

    def _update_tooltip(self) -> None:
        tooltip = f"{APP_DISPLAY_NAME} {APP_VERSION}"
        if self._status_text:
            tooltip += f"\n{self._status_text}"
        if self.hotkey.combination:
            tooltip += f"\nAtalho: {pretty_hotkey(self.hotkey.combination)}"
        if getattr(self, "_recording", False):
            tooltip += "\n⏸ Gravação pausada" if getattr(self, "_recording_paused", False) \
                else "\n⏺ Gravando a tela"
        if getattr(self, "_dnd_until", None):
            tooltip += f"\n🔕 Não perturbe até {self._dnd_until:%H:%M}"
        if getattr(self, "clip_hotkey", None) and self.clip_hotkey.combination:
            tooltip += f"\nTexto copiado: {pretty_hotkey(self.clip_hotkey.combination)}"
        self.tray.setToolTip(tooltip)

    def _on_online_changed(self, online: bool, text: str) -> None:
        """Indicador no ícone: verde = IA online, amarelo = modo offline."""
        self._status_text = text
        if online != self._online:
            self._online = online
            self.tray.setIcon(theme.create_app_icon(theme.SUCCESS if online else theme.WARNING))
        if hasattr(self, "hotkey"):
            self._update_tooltip()

    def start(self) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
            self.notify("SupAux está rodando na bandeja. Clique duas vezes no ícone para abrir.")
        else:
            # Sem bandeja (alguns ambientes Linux): ainda assim abre o chat
            log.warning("Bandeja do sistema indisponível; exibindo a janela diretamente.")
            self.chat.show_and_raise()
        if self.should_offer_setup():
            QTimer.singleShot(600, self.open_api_key_dialog)

    def should_offer_setup(self) -> bool:
        """Primeiro uso: sem chave e o usuário ainda não escolheu 'Usar sem IA'."""
        if llm_config.ai_configured(self.settings):  # chave ou servidor compatível
            return False
        return not QSettings(ORG_NAME, APP_NAME).value(ONBOARDING_KEY, False, type=bool)

    @pyqtSlot()
    def open_api_key_dialog(self) -> None:
        parent = self.chat if self.chat.isVisible() else None
        dialog = ApiKeyDialog(self.env_path, self.settings, parent)
        dialog.exec()
        QSettings(ORG_NAME, APP_NAME).setValue(ONBOARDING_KEY, True)  # não insiste de novo
        if dialog.saved:
            self.chat.set_agent(build_agent(self.settings))  # IA passa a valer na hora
            self.chat.show_and_raise()
        dialog.deleteLater()

    # ------------------------------ slots -------------------------------- #
    @pyqtSlot(QSystemTrayIcon.ActivationReason)
    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.chat.show_and_raise()
        elif reason == QSystemTrayIcon.ActivationReason.MiddleClick:
            self.chat.toggle_visibility()

    @pyqtSlot()
    def _on_hidden_to_tray(self) -> None:
        # Explica o comportamento apenas na primeira vez para não incomodar
        if not self._hide_hint_shown:
            self._hide_hint_shown = True
            self.notify("O SupAux continua ativo na bandeja. Use \"Sair\" no menu para encerrar.")

    def about_text(self) -> str:
        import platform

        from PyQt6.QtCore import PYQT_VERSION_STR, QT_VERSION_STR

        return (f"<b>{APP_DISPLAY_NAME}</b><br>Versão {APP_VERSION}<br><br>"
                f"Python {platform.python_version()} · Qt {QT_VERSION_STR} · "
                f"PyQt {PYQT_VERSION_STR} · {platform.system()} {platform.release()}<br><br>"
                f"<b>Pasta do app:</b> {Path.cwd()}<br>"
                f"<b>Logs:</b> {log_dir()}<br><br>"
                "Em caso de problema, envie o arquivo <code>supaux.log</code> da pasta de logs "
                "(menu Abrir pasta → Logs).")

    @pyqtSlot()
    def open_manual(self) -> None:
        path = manual.manual_path()
        if path is None:
            self.chat.show_and_raise()
            self.chat.add_message(manual.command(), "bot")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    @pyqtSlot()
    def show_about(self) -> None:
        box = QMessageBox(self.chat if self.chat.isVisible() else None)
        box.setWindowTitle("Sobre o SupAux")
        box.setIconPixmap(theme.create_app_icon().pixmap(64, 64))
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(self.about_text())
        box.exec()

    @pyqtSlot(int)
    def _apply_input_history(self) -> None:
        """↑/↓ lembra as mensagens entre execuções só se o histórico estiver ligado."""
        if self.settings.save_history:
            self.chat.input.set_history_file(INPUT_HISTORY_FILE)
        else:
            self.chat.input.set_history_file(None)
            INPUT_HISTORY_FILE.unlink(missing_ok=True)

    def _on_color_scheme_changed(self, *_args) -> None:
        if self.settings.theme == theme.AUTO:
            theme.apply_theme(self.app, theme.AUTO, self.settings.font_size)

    def zoom(self, delta: int) -> None:
        """Ctrl+/Ctrl- no chat (delta 0 = tamanho padrão). Persiste a preferência."""
        size = theme.DEFAULT_FONT_PT if delta == 0 else self.settings.font_size + delta
        size = max(theme.MIN_FONT_PT, min(theme.MAX_FONT_PT, size))
        if size != self.settings.font_size:
            self.settings.font_size = size
            self.settings.save()
            theme.apply_theme(self.app, self.settings.theme, size)

    @pyqtSlot()
    def _kb_folders_signature(self) -> frozenset:
        """Assinatura da base local + base da equipe (<pasta da equipe>/base)."""
        signature = _folder_signature(Path(self.settings.knowledge_base_dir))
        team = self.settings.team_folder.strip()
        if team:
            signature |= _folder_signature(Path(team) / "base")
        return signature

    def _check_knowledge_base(self) -> None:
        if not self.settings.auto_reindex:
            return
        signature = self._kb_folders_signature()
        if signature != self._kb_signature and not self.chat.is_busy:
            self._kb_signature = signature
            self.chat.refresh_knowledge_base()

    @pyqtSlot()
    def open_settings(self) -> None:
        if self._settings_dialog is not None:  # já aberto: só traz para frente
            self._settings_dialog.raise_()
            self._settings_dialog.activateWindow()
            return
        parent = self.chat if self.chat.isVisible() else None
        # recarrega: o chat pode ter mudado algo (ex.: /banco troca o perfil ativo)
        self.settings = AppSettings.load()
        self._settings_dialog = SettingsDialog(self.settings, parent)
        try:
            if self._settings_dialog.exec() == QDialog.DialogCode.Accepted:
                old, self.settings = self.settings, self._settings_dialog.result_settings()
                self.settings.save()
                self._apply_hotkey()
                if old.save_history != self.settings.save_history:
                    self._apply_input_history()
                if (old.theme, old.font_size) != (self.settings.theme, self.settings.font_size):
                    theme.apply_theme(self.app, self.settings.theme, self.settings.font_size)
                wanted =self._settings_dialog.autostart.isChecked()
                if autostart.is_supported() and wanted != autostart.is_enabled():
                    if not autostart.set_enabled(wanted):
                        self.notify("Não foi possível alterar o início automático (veja o log).")
                if _agent_fields(old) != _agent_fields(self.settings):
                    self.chat.set_agent(build_agent(self.settings))
                log.info("Configurações salvas.")
        finally:
            self._settings_dialog.deleteLater()
            self._settings_dialog = None

    @pyqtSlot(str)
    def _on_response_while_hidden(self, text: str) -> None:
        """Resposta longa terminou com o chat na bandeja: avisa (clicar abre o chat)."""
        preview = " ".join(text.replace("*", "").replace("#", "").split())
        self.notify("Resposta pronta: " + (preview[:120] + "…" if len(preview) > 120 else preview))

    @pyqtSlot(list)
    def import_documents(self, paths: list) -> None:
        """Arquivos soltos no chat: copia para a base e reindexa."""
        try:
            copied, skipped = import_files(paths, self.settings.knowledge_base_dir)
        except OSError as exc:
            self.chat.add_message(f"⚠ Não foi possível importar: {exc}", "error")
            return
        if skipped:
            self.chat.add_message(
                "Ignorados (formato não suportado): " + ", ".join(f"`{s}`" for s in skipped[:10]),
                "bot")
        if copied:
            self.chat.add_message(
                f"📥 {len(copied)} documento(s) adicionado(s) à base: "
                + ", ".join(f"`{c}`" for c in copied[:10]), "bot")
            # a reindexação explícita abaixo já cobre a mudança: evita repetir no automático
            self._kb_signature = self._kb_folders_signature()
            self.chat.reindex()

    @pyqtSlot()
    def ask_about_clipboard(self) -> None:
        """Abre o chat com o texto copiado (erro, log, e-mail do cliente) já citado."""
        text = QApplication.clipboard().text().strip()
        if not text:
            self.chat.show_and_raise()
            self.chat.add_message("A área de transferência está vazia: copie o texto do erro "
                                  "(Ctrl+C) e tente de novo.", "error")
            return
        if len(text) > MAX_CLIPBOARD_CHARS:
            text = text[:MAX_CLIPBOARD_CHARS] + "\n[…texto cortado…]"
        self.chat.ask_about(text)

    @pyqtSlot(bool)
    def _sync_privacy_action(self, on: bool) -> None:
        if self.privacy_action.isChecked() != on:  # mudou pelo atalho no chat
            self.privacy_action.blockSignals(True)
            self.privacy_action.setChecked(on)
            self.privacy_action.blockSignals(False)

    @pyqtSlot(str)
    def email_answer(self, text: str) -> None:
        """Pede destinatário e assunto; o envio passa pela confirmação de sempre (/email)."""
        to, ok = QInputDialog.getText(self.chat, "Enviar por e-mail",
                                      "Para (separe vários por vírgula):",
                                      text=self.settings.email_default_to)
        if not ok or not to.strip():
            return
        first = next((line.strip("#*> ").strip() for line in text.splitlines() if line.strip()), "")
        default = f"Suporte técnico - {first[:60]}" if first else "Suporte técnico"
        subject, ok = QInputDialog.getText(self.chat, "Enviar por e-mail", "Assunto:", text=default)
        if not ok or not subject.strip():
            return
        to, subject = to.strip(), " ".join(subject.replace("|", "-").split())
        self.chat.run_command(f"/email {to.replace('|', ',')} | {subject} | {text}",
                              f"✉ Enviar a resposta por e-mail para {to}")

    @pyqtSlot(bool)
    def _save_on_top(self, on: bool) -> None:
        settings = AppSettings.load()  # relê: não sobrescreve o que mudou em outro lugar
        settings.chat_on_top = on
        settings.save()
        self.settings.chat_on_top = on

    @pyqtSlot(str, str)
    def save_solution(self, question: str, answer: str) -> None:
        """Resposta que resolveu vira artigo na base (<base>/solucoes/*.md) e é indexada."""
        first_line = " ".join(question.split())
        default = first_line if len(first_line) <= 80 else first_line[:77] + "…"
        title, ok = QInputDialog.getText(
            self.chat, "Salvar na base de conhecimento",
            "Título do artigo (usado na busca e na citação):", text=default)
        if not ok or not title.strip():
            return
        try:
            path = save_solution(self.settings.knowledge_base_dir, title, question, answer)
        except OSError as exc:
            self.chat.add_message(f"⚠ Não foi possível salvar na base: {exc}", "error")
            return
        self.chat.add_message(
            f"📚 Salvo na base como [{path.name}]({path.resolve().as_uri()}). "
            "Já entra nas próximas buscas.", "bot")
        self._kb_signature = self._kb_folders_signature()
        self.chat.refresh_knowledge_base()  # na fila do worker, sem mensagem extra

    @pyqtSlot()
    def pick_log_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self.chat if self.chat.isVisible() else None, "Analisar arquivo de log", "",
            "Logs (*.log *.txt *.out *.err);;Todos os arquivos (*)")
        if path:
            self.chat.analyze_log(path)

    @pyqtSlot()
    def report_problem(self) -> None:
        """Pacote para o responsável pela ferramenta: log, testes do ambiente e configurações."""
        parent = self.chat if self.chat.isVisible() else None
        description, ok = QInputDialog.getMultiLineText(
            parent, "Relatar problema do SupAux",
            "O que aconteceu? (opcional — ex.: o que você fez e a mensagem que apareceu)")
        if not ok:
            return
        dest = QFileDialog.getExistingDirectory(parent, "Onde salvar o relato?", str(Path.home()))
        if not dest:
            return
        settings = AppSettings.load()

        def done(result) -> None:
            if isinstance(result, Exception):
                self.chat.add_message(f"⚠ Não foi possível gerar o relato: {result}", "error")
            else:
                self.chat.add_message(
                    f"🧰 Relato gerado: [{result.name}]({result.as_uri()}). Envie este arquivo ao "
                    "responsável pelo SupAux.\n\n*Leva o log do aplicativo (com dados pessoais "
                    "mascarados), testes de IA/banco/e-mail e as configurações; nunca o .env, "
                    "conversas, notas ou a base.*", "bot")
            self.chat.show_and_raise()

        run_in_background(lambda: create_problem_report(Path(dest), log_dir(), settings, description),
                          done, owner=self)

    @pyqtSlot()
    def make_backup(self) -> None:
        """Gera um .zip com os dados (sem o .env) numa pasta escolhida, fora da thread da GUI."""
        dest = QFileDialog.getExistingDirectory(
            self.chat if self.chat.isVisible() else None, "Onde salvar o backup do SupAux?",
            str(Path.home()))
        if not dest:
            return
        settings = AppSettings.load()

        def done(result) -> None:
            if isinstance(result, Exception):
                self.chat.add_message(f"⚠ Não foi possível fazer o backup: {result}", "error")
            else:
                path, count = result
                self.chat.add_message(
                    f"💾 Backup criado com {count} arquivo(s): [{path.name}]({path.as_uri()})\n\n"
                    "*A chave da OpenAI e as senhas (.env) não vão no backup.*", "bot")
            self.chat.show_and_raise()

        run_in_background(lambda: create_backup(Path(dest), settings), done, owner=self)

    @pyqtSlot()
    def check_reminders(self) -> None:
        now = datetime.now()
        quiet = self.do_not_disturb()
        for reminder in self.reminders.pop_due(now):
            late = now - reminder.due
            suffix = f" (era para {reminder.due:%H:%M})" if late.total_seconds() > 120 else ""
            self.chat.add_message(reminders_mod.fired_message(reminder, now), "bot")
            self.to_phone("lembretes", f"⏰ Lembrete: {reminder.text}{suffix}")
            # lembrete foi pedido explicitamente: avisa mesmo com as notificações desligadas
            if quiet:
                self._dnd_missed += 1
            elif self.tray.isVisible():
                self.tray.showMessage("⏰ Lembrete - SupAux", reminder.text + suffix,
                                      QSystemTrayIcon.MessageIcon.Information, 15000)
            else:
                self.chat.show_and_raise()

    @pyqtSlot(str)
    def _on_monitor_alert(self, text: str) -> None:
        """Monitor encontrou algo: avisa sempre (foi pedido explicitamente com /monitorar)."""
        first = text.split("\n", 1)[0].replace("*", "").replace("`", "")
        self.to_phone("monitores", first)  # só a primeira linha: as linhas do banco ficam no chat
        if self.do_not_disturb():
            self._dnd_missed += 1
        elif self.tray.isVisible():
            self.tray.showMessage("🔔 Monitor - SupAux", first,
                                  QSystemTrayIcon.MessageIcon.Warning, 15000)

    def check_team_inbox(self) -> None:
        """Lembretes enviados por colegas entram na lista local; atendimentos são avisados."""
        folder = self.settings.team_folder.strip()
        if not folder and appdb.current() is None:
            return
        team_dir = Path(folder) if folder else None
        arrived = []
        for item in handoff.pending(team_dir, team.user_name()):
            if item.kind == handoff.KIND_REMINDER and item.due_dt is not None:
                self.reminders.add(item.due_dt, item.text)  # toca no horário, como os locais
                handoff.mark_read(item)
                self.chat.add_message(f"⏰ **{item.sender}** criou um lembrete para você "
                                      f"({item.due}): {item.text}", "bot")
                arrived.append(item)
            elif str(item.path or f"caixa:{item.id}") not in self._inbox_notified:
                self._inbox_notified.add(str(item.path or f"caixa:{item.id}"))
                arrived.append(item)
        fresh = [i for i in arrived if i.kind != handoff.KIND_REMINDER]
        phone_lines = [i.text if i.kind == handoff.KIND_NOTICE else
                       f"📨 {i.sender} passou um atendimento para você (veja com /recebidos)."
                       for i in fresh]
        if phone_lines:
            self.to_phone("equipe", "\n".join(phone_lines))
        if fresh:
            self.chat.add_message(handoff.notice(handoff.pending(team_dir, team.user_name())), "bot")
        if arrived:
            self.notify(f"{len(arrived)} novo(s) de colegas. Veja no chat.")

    def check_team_version(self) -> None:
        """O SupAux fica aberto por dias: confere de tempos em tempos se há versão nova."""
        folder = self.settings.team_folder.strip()
        notice = team.newer_version(Path(folder), APP_VERSION) if folder else ""
        if not notice or notice == self._version_notified:
            return
        self._version_notified = notice
        self.chat.add_message(notice, "bot")
        self.notify("Há uma versão nova do SupAux. Veja no chat.")

    def _on_recording_changed(self, on: bool) -> None:
        self.record_action.setText("Parar gravação da tela" if on else "Gravar a tela")
        self._recording = on
        self._recording_paused = False
        self.pause_record_action.setVisible(on)
        self.record_window_action.setVisible(not on)
        self.pause_record_action.setText("Pausar gravação")
        combination = self.settings.record_pause_hotkey.strip()
        if on and combination and self.pause_hotkey.register(combination):
            self.pause_record_action.setText(f"Pausar gravação ({pretty_hotkey(combination)})")
        elif not on:
            self.pause_hotkey.unregister()
        self._update_tooltip()

    def _on_recording_paused(self, paused: bool) -> None:
        self._recording_paused = paused
        label = "Continuar gravação" if paused else "Pausar gravação"
        if self.pause_hotkey.combination:
            label += f" ({pretty_hotkey(self.pause_hotkey.combination)})"
        self.pause_record_action.setText(label)
        self._update_tooltip()

    def _on_recording_notice(self, message: str) -> None:
        # aviso importante: sai mesmo no "Não perturbe" (quem grava precisa saber como parar)
        if self.tray.isVisible():
            self.tray.showMessage("SupAux", message, QSystemTrayIcon.MessageIcon.Information, 6000)

    def _refresh_update_action(self) -> None:
        info = updater.ready_update(APP_VERSION) if getattr(sys, "frozen", False) else None
        self._ready_update = info
        self.install_update_action.setVisible(info is not None)
        if info:
            self.install_update_action.setText(f"Instalar atualização {info['versao']} e reiniciar")

    @pyqtSlot()
    def install_update(self) -> None:
        """Fecha o SupAux e deixa o script trocar os arquivos e reabrir o programa."""
        info = updater.ready_update(APP_VERSION)  # confere de novo: o arquivo não mudou
        if info is None or not getattr(sys, "frozen", False):
            self.notify("Nenhuma atualização pronta. Use /atualizar no chat.")
            return
        answer = QMessageBox.question(
            None, "Instalar atualização",
            f"Instalar o SupAux {info['versao']} agora?\n\nO SupAux fecha, troca os arquivos e abre de "
            "novo em alguns segundos. Suas configurações, histórico e licença ficam como estão.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        if self.chat.recorder.recording:
            self.chat.recorder.stop_and_wait()
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        try:
            subprocess.Popen(updater.install_command(info, Path(sys.executable).parent, os.getpid()),
                             creationflags=flags, close_fds=True)
        except OSError as exc:
            log.warning("Não foi possível iniciar a instalação: %s", exc)
            self.notify(f"Não foi possível iniciar a instalação: {exc}")
            return
        log.info("Instalando a atualização %s; encerrando.", info["versao"])
        self.quit()

    def to_phone(self, event: str, text: str) -> None:
        """Manda o aviso também para o celular (Telegram/WhatsApp), se este tipo estiver ligado.

        No "Não perturbe" nada sai: quando ele termina, vai um resumo com a quantidade."""
        if not phone_alerts.PhoneConfig.from_settings(self.settings).wants(event):
            return
        if not _on_call_allows(self, event):
            log.info("Aviso no celular não enviado: fora do horário e outra pessoa está de plantão")
            return
        if self.do_not_disturb():
            self._phone_held += 1
            return
        self._send_to_phone(text)

    def _send_to_phone(self, text: str) -> None:
        cfg = phone_alerts.PhoneConfig.from_settings(self.settings)
        if not cfg.enabled:
            return

        def done(results) -> None:
            failed = str(results) if isinstance(results, Exception) else phone_alerts.failures(results)
            if failed and not self._phone_error_shown:
                self._phone_error_shown = True
                self.chat.add_message(f"⚠ Um aviso não chegou no celular: {failed}. Veja `/celular`.",
                                      "error")

        run_in_background(lambda: phone_alerts.send(text, cfg), done, owner=self)

    def notify(self, message: str) -> None:
        if self.settings.show_tray_notifications and self.tray.isVisible() \
                and not self.do_not_disturb():
            self.tray.showMessage(
                "SupAux", message, QSystemTrayIcon.MessageIcon.Information, 4000
            )

    @pyqtSlot()
    def quit(self) -> None:
        log.info("Encerrando SupAux.")
        self.hotkey.unregister()
        self.clip_hotkey.unregister()
        self.pause_hotkey.unregister()
        self.tray.hide()
        self.chat.shutdown()
        self.app.quit()


_UI_ONLY_FIELDS = {"hotkey", "hotkey_enabled", "clipboard_hotkey", "record_pause_hotkey", "chat_on_top", "show_tray_notifications",
                   "theme", "font_size", "auto_reindex"}


def _agent_fields(settings: AppSettings) -> dict:
    """Configurações que exigem recriar o agente (IA, base, banco, e-mail)."""
    return {k: v for k, v in vars(settings).items() if k not in _UI_ONLY_FIELDS}
