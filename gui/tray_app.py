"""Ícone na bandeja do sistema (QSystemTrayIcon) e seu menu de contexto."""
from __future__ import annotations

import logging

from PyQt6.QtCore import QObject, pyqtSlot
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QApplication, QDialog, QMenu, QSystemTrayIcon

from core import autostart
from core.agent import SupportAgent, build_agent
from core.config import APP_DISPLAY_NAME, AppSettings
from gui import theme
from gui.chat_window import ChatWindow
from gui.hotkey import GlobalHotkey, pretty_hotkey
from gui.settings_dialog import SettingsDialog
from rag.ingestion import import_files

log = logging.getLogger(__name__)


class TrayApp(QObject):
    """Controlador da aplicação em segundo plano."""

    def __init__(self, app: QApplication, agent: SupportAgent) -> None:
        super().__init__(app)
        self.app = app
        self.settings = AppSettings.load()
        self._settings_dialog: SettingsDialog | None = None
        self._hide_hint_shown = False

        self.chat = ChatWindow(agent)
        self.chat.hidden_to_tray.connect(self._on_hidden_to_tray)
        self.chat.settings_requested.connect(self.open_settings)
        self.chat.files_dropped.connect(self.import_documents)
        self.chat.response_ready_hidden.connect(self._on_response_while_hidden)

        self.tray = QSystemTrayIcon(theme.create_app_icon(), self)
        self.tray.activated.connect(self._on_activated)
        self.tray.messageClicked.connect(self.chat.show_and_raise)
        self.menu = self._build_menu()  # manter referência (evita coleta pelo GC)
        self.tray.setContextMenu(self.menu)

        self.hotkey = GlobalHotkey(self)
        self.hotkey.activated.connect(self.chat.toggle_visibility)
        self._apply_hotkey()

    # ------------------------------ setup -------------------------------- #
    def _build_menu(self) -> QMenu:
        menu = QMenu()
        self.open_action = QAction("Abrir Chat", menu)
        font = self.open_action.font()
        font.setBold(True)  # ação padrão (duplo clique) em negrito, como no Windows
        self.open_action.setFont(font)
        self.open_action.triggered.connect(self.chat.show_and_raise)

        reindex_action = QAction("Reindexar base de conhecimento", menu)
        reindex_action.triggered.connect(self.chat.reindex)

        settings_action = QAction("Configurações", menu)
        settings_action.triggered.connect(self.open_settings)

        quit_action = QAction("Sair", menu)
        quit_action.triggered.connect(self.quit)

        menu.addAction(self.open_action)
        menu.addAction(reindex_action)
        menu.addAction(settings_action)
        menu.addSeparator()
        menu.addAction(quit_action)
        return menu

    def _apply_hotkey(self) -> None:
        self.hotkey.unregister()
        if self.settings.hotkey_enabled:
            self.hotkey.register(self.settings.hotkey)
        tooltip = APP_DISPLAY_NAME
        if self.hotkey.combination:
            tooltip += f"\nAtalho: {pretty_hotkey(self.hotkey.combination)}"
        self.tray.setToolTip(tooltip)

    def start(self) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
            self.notify("SupAux está rodando na bandeja. Clique duas vezes no ícone para abrir.")
        else:
            # Sem bandeja (alguns ambientes Linux): ainda assim abre o chat
            log.warning("Bandeja do sistema indisponível; exibindo a janela diretamente.")
            self.chat.show_and_raise()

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

    @pyqtSlot()
    def open_settings(self) -> None:
        if self._settings_dialog is not None:  # já aberto: só traz para frente
            self._settings_dialog.raise_()
            self._settings_dialog.activateWindow()
            return
        parent = self.chat if self.chat.isVisible() else None
        self._settings_dialog = SettingsDialog(self.settings, parent)
        try:
            if self._settings_dialog.exec() == QDialog.DialogCode.Accepted:
                old, self.settings = self.settings, self._settings_dialog.result_settings()
                self.settings.save()
                self._apply_hotkey()
                wanted = self._settings_dialog.autostart.isChecked()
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
            self.chat.reindex()

    def notify(self, message: str) -> None:
        if self.settings.show_tray_notifications and self.tray.isVisible():
            self.tray.showMessage(
                "SupAux", message, QSystemTrayIcon.MessageIcon.Information, 4000
            )

    @pyqtSlot()
    def quit(self) -> None:
        log.info("Encerrando SupAux.")
        self.hotkey.unregister()
        self.tray.hide()
        self.chat.shutdown()
        self.app.quit()


_UI_ONLY_FIELDS = {"hotkey", "hotkey_enabled", "show_tray_notifications"}


def _agent_fields(settings: AppSettings) -> dict:
    """Configurações que exigem recriar o agente (IA, base, banco, e-mail)."""
    return {k: v for k, v in vars(settings).items() if k not in _UI_ONLY_FIELDS}
