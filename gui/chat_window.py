"""Janela de chat do agente.

- Fechar no "X" (ou Esc) apenas OCULTA a janela: o app continua na bandeja.
- As chamadas ao agente rodam numa QThread dedicada, então a UI nunca congela
  enquanto o LLM "pensa".
"""
from __future__ import annotations

import html
import json
import logging
import re
import threading
import time
import unicodedata
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import (
    QBuffer,
    QByteArray,
    QEvent,
    QIODevice,
    QObject,
    QSize,
    Qt,
    QThread,
    QTimer,
    QUrl,
    pyqtSignal,
    pyqtSlot,
)
from PyQt6.QtGui import (
    QCloseEvent,
    QDragEnterEvent,
    QDropEvent,
    QImage,
    QGuiApplication,
    QKeyEvent,
    QKeySequence,
    QShortcut,
    QTextCursor,
)
from PyQt6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core import completion, conversation_export
from core.agent import SupportAgent
from core.config import APP_DISPLAY_NAME
from core.feedback import record_feedback
from core.notes import find_clients
from core.tickets import TicketDraft
from core.privacy import mask_sensitive
from tools.email_tools import EmailDraft
from gui import theme
from gui.screen_capture import RegionSelector, grab_screen_under_cursor
from gui.screen_recorder import ScreenRecorder, capturable_windows
from gui.voice_recorder import VoiceRecorder
from core import dictation, recordings

log = logging.getLogger(__name__)


_CODE_BLOCK = re.compile(r"(?:```|~~~)[\w+-]*\n(.*?)(?:```|~~~)", re.S)


def code_blocks(text: str) -> list[str]:
    """Conteúdo dos blocos ``` de uma mensagem (SQL, comandos, scripts)."""
    return [block.strip("\n") for block in _CODE_BLOCK.findall(text) if block.strip()]


_TABLE_SEP = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?$")


def tables_as_tsv(text: str) -> str:
    """Tabelas Markdown da mensagem em texto separado por tabulação (cola certo no Excel)."""
    tables, current = [], []
    for line in text.splitlines() + [""]:
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|") and len(stripped) > 1:
            if not _TABLE_SEP.match(stripped):
                cells = re.split(r"(?<!\\)\|", stripped[1:-1])
                current.append("\t".join(c.strip().replace("\\|", "|").strip("`")
                                         for c in cells))
        elif current:
            tables.append("\n".join(current))
            current = []
    return "\n\n".join(tables)


def _fold(text: str) -> str:
    """Minúsculas e sem acentos, para localizar 'sessao' em 'Sessão'."""
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))

MAX_ATTACHED_IMAGES = 3
MAX_IMAGE_SIDE = 1568  # px: acima disso a OpenAI reduz de qualquer jeito (só gastaria tokens)
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")


def image_to_png(image: QImage) -> bytes:
    """QImage -> PNG, reduzida para no máximo MAX_IMAGE_SIDE no maior lado."""
    if max(image.width(), image.height()) > MAX_IMAGE_SIDE:
        image = image.scaled(MAX_IMAGE_SIDE, MAX_IMAGE_SIDE, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    buffer.close()
    return bytes(data)


WELCOME_MESSAGE = (
    "Olá! Sou o **SupAux**, seu assistente de suporte técnico.\n\n"
    "Posso consultar manuais e notas de versão, rodar consultas de diagnóstico "
    "(somente leitura) no banco e enviar e-mails técnicos. Como posso ajudar?\n\n"
    "*Digite `/ajuda` para ver os comandos.*"
)


def _is_nfe_xml(path: str) -> bool:
    """O começo do arquivo parece de uma NF-e/NFC-e? (só lê os primeiros 64 KB)"""
    from core import nfe_xml

    try:
        with open(path, "rb") as fh:
            return nfe_xml.looks_like_nfe(fh.read(64 * 1024))
    except OSError:
        return False


# --------------------------------------------------------------------------- #
# Worker: executa o agente fora da thread da GUI
# --------------------------------------------------------------------------- #

class ConfirmationRequest:
    """Pergunta da thread do worker para a GUI; o worker aguarda a resposta."""

    def __init__(self, draft) -> None:  # EmailDraft ou TicketDraft
        self.draft = draft
        self.approved = False
        self._done = threading.Event()

    def answer(self, approved: bool) -> None:
        self.approved = approved
        self._done.set()

    def wait(self) -> bool:
        self._done.wait()
        return self.approved


class AgentWorker(QObject):
    response_ready = pyqtSignal(str)
    error = pyqtSignal(str)
    notice = pyqtSignal(str)                  # aviso espontâneo (ex.: modo offline)
    progress = pyqtSignal(str)                # etapa atual (ex.: "Consultando o banco")
    partial = pyqtSignal(str)                 # texto parcial da resposta (streaming)
    status_changed = pyqtSignal(str, bool)    # (texto, online?)
    confirmation_needed = pyqtSignal(object)  # ConfirmationRequest
    alert = pyqtSignal(str)                   # aviso de monitor (/monitorar)
    catalog_ready = pyqtSignal(object)        # completion.Catalog para o autocompletar

    STREAM_MIN_INTERVAL_S = 0.06  # ~16 atualizações/s: fluido sem sobrecarregar o Markdown

    def __init__(self, agent: SupportAgent) -> None:
        super().__init__()
        self._pending: ConfirmationRequest | None = None
        self._shutting_down = False
        self._agent = agent
        self._attach(agent)

    def _attach(self, agent: SupportAgent) -> None:
        self._agent = agent
        if hasattr(agent, "confirm_email"):
            agent.confirm_email = self._confirm_email
        if hasattr(agent, "confirm_ticket"):
            agent.confirm_ticket = self._confirm_email  # mesma espera; a GUI vê o tipo do rascunho
        if hasattr(agent, "on_progress"):
            agent.on_progress = self.progress.emit
        if hasattr(agent, "on_token"):
            agent.on_token = self._on_token
        self._last_partial = 0.0

    def _on_token(self, text: str) -> None:
        """Chamado a cada token (thread do worker); repassa à GUI com limite de taxa.
        O texto final chega completo em `response_ready`, então nada se perde."""
        now = time.monotonic()
        if now - self._last_partial >= self.STREAM_MIN_INTERVAL_S:
            self._last_partial = now
            self.partial.emit(text)

    def cancel_current(self) -> None:
        """Chamado DIRETO da thread da GUI (a do worker está ocupada respondendo):
        só sinaliza o agente, que interrompe no próximo pedaço de texto."""
        if hasattr(self._agent, "cancel"):
            self._agent.cancel()

    def _confirm_email(self, draft: EmailDraft) -> bool:
        """Chamado pelo agente NA THREAD DO WORKER: bloqueia até o usuário responder."""
        if self._shutting_down:
            return False
        self._pending = ConfirmationRequest(draft)
        self.confirmation_needed.emit(self._pending)
        approved = self._pending.wait()
        self._pending = None
        return approved

    def cancel_pending(self) -> None:
        """Chamado pela GUI no encerramento, para não deixar o worker travado."""
        self._shutting_down = True
        if self._pending is not None:
            self._pending.answer(False)

    def _emit_status(self) -> None:
        if hasattr(self._agent, "status"):
            self.status_changed.emit(*self._agent.status())
        if hasattr(self._agent, "completion_catalog"):
            try:  # nomes de consultas/modelos podem ter mudado: atualiza o autocompletar
                self.catalog_ready.emit(self._agent.completion_catalog())
            except Exception:  # noqa: BLE001 - autocompletar é só conveniência
                log.debug("Falha ao montar o catálogo do autocompletar", exc_info=True)

    @pyqtSlot()
    def warmup(self) -> None:
        try:
            if hasattr(self._agent, "warmup"):
                text = self._agent.warmup()
                if text:
                    self.notice.emit(text)
        except Exception as exc:  # noqa: BLE001
            log.exception("Falha ao preparar o agente")
            self.error.emit(f"falha ao carregar a base de conhecimento: {exc}")
        self._emit_status()

    @pyqtSlot()
    def refresh_knowledge_base(self) -> None:
        """Reindexação automática (pasta mudou): só avisa se algo entrou ou saiu."""
        try:
            if hasattr(self._agent, "refresh_knowledge_base"):
                text = self._agent.refresh_knowledge_base()
                if text:
                    self.notice.emit(text)
        except Exception:  # noqa: BLE001 - tenta de novo na próxima mudança
            log.exception("Falha na reindexação automática")

    @pyqtSlot()
    def check_monitors(self) -> None:
        """Roda os monitores vencidos (/monitorar); cada aviso vira mensagem + bandeja."""
        try:
            if hasattr(self._agent, "run_due_monitors"):
                for text in self._agent.run_due_monitors():
                    self.alert.emit(text)
        except Exception:  # noqa: BLE001 - tenta de novo no próximo ciclo
            log.exception("Falha ao rodar os monitores")
        try:  # banco do SupAux: religa se estava fora e importa o que ficou em arquivo
            if hasattr(self._agent, "storage_tick"):
                text = self._agent.storage_tick()
                if text:
                    self.notice.emit(text)
                    self._emit_status()
        except Exception:  # noqa: BLE001 - tenta de novo no próximo ciclo
            log.exception("Falha ao religar o banco do SupAux")

    @pyqtSlot(str, object)
    def process(self, message: str, images: list | None = None) -> None:
        try:
            if images:
                reply = self._agent.invoke(message, images=images)
            else:
                reply = self._agent.invoke(message)
            self.response_ready.emit(reply)
        except Exception as exc:  # noqa: BLE001 - qualquer falha vira mensagem na UI
            log.exception("Erro ao processar mensagem")
            self.error.emit(str(exc) or exc.__class__.__name__)
        self._emit_status()

    @pyqtSlot()
    def reset(self) -> None:
        self._agent.reset()

    @pyqtSlot(object)
    def set_agent(self, agent: SupportAgent) -> None:
        self._attach(agent)
        self.warmup()


# --------------------------------------------------------------------------- #
# Widgets auxiliares
# --------------------------------------------------------------------------- #
class DictationJob(QThread):
    """Transcreve o áudio do ditado fora da thread da GUI e apaga o arquivo no fim."""
    done = pyqtSignal(str, str)  # texto, erro

    def __init__(self, path: str, settings, online: bool, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.path, self.settings, self.online = path, settings, online

    def run(self) -> None:
        text, error = "", ""
        try:
            text = dictation.transcribe(Path(self.path), self.settings, self.online)
        except dictation.DictationError as exc:
            error = str(exc)
        except Exception as exc:  # noqa: BLE001 - nunca derruba a janela
            log.exception("Ditado falhou")
            error = f"Não foi possível transcrever o áudio: {exc}"
        finally:
            try:
                Path(self.path).unlink(missing_ok=True)
            except OSError:
                pass
        self.done.emit(text, error)


def _file_link(path: Path) -> str:
    """URL `file:///` com espaços e acentos codificados (senão o link do Markdown quebra)."""
    return bytes(QUrl.fromLocalFile(str(path.resolve())).toEncoded()).decode("ascii")


class MessageBubble(QWidget):
    """Uma mensagem (usuário, bot ou erro) com horário e, nas respostas, 👍/👎."""

    rated = pyqtSignal(bool)  # True = 👍
    save_requested = pyqtSignal()  # "Salvar na base de conhecimento"
    rewrite_requested = pyqtSignal()  # "Reescrever para o cliente"
    email_requested = pyqtSignal()    # "Enviar por e-mail…"

    MAX_WIDTH_RATIO = 0.78

    def __init__(self, text: str, role: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.role = role
        self.raw_text = text  # Markdown original, para "Copiar"
        self.privacy = False  # 🙈 mostra CPF/e-mail/telefone mascarados (tela compartilhada)
        self.created_at = datetime.now()
        is_user = role == "user"

        self.label = QLabel(text)
        self.label.setObjectName(
            {"user": "UserBubble", "bot": "BotBubble"}.get(role, "ErrorBubble")
        )
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.LinksAccessibleByMouse
        )
        self.label.setOpenExternalLinks(True)
        # Respostas do bot suportam Markdown; texto do usuário é exibido literalmente
        self.label.setTextFormat(
            Qt.TextFormat.PlainText if is_user else Qt.TextFormat.MarkdownText
        )
        self.label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        self.label.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.label.customContextMenuRequested.connect(self._show_context_menu)

        stamp = QLabel(self.created_at.strftime("%H:%M"))
        stamp.setObjectName("Timestamp")

        self._meta = QHBoxLayout()  # horário (+ botões de avaliação nas respostas)
        self._meta.setContentsMargins(0, 0, 0, 0)
        self._meta.setSpacing(2)
        if is_user:
            self._meta.addStretch(1)
        self._meta.addWidget(stamp)
        if not is_user:
            self._meta.addStretch(1)
        self.question: str | None = None
        self._rate_buttons: list[QPushButton] = []

        col = QVBoxLayout()
        col.setSpacing(2)
        col.setContentsMargins(0, 0, 0, 0)
        col.addWidget(self.label)
        col.addLayout(self._meta)

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 4, 12, 4)
        if is_user:
            row.addStretch(1)
            row.addLayout(col)
        else:
            row.addLayout(col)
            row.addStretch(1)

    def _show_context_menu(self, pos) -> None:
        menu = QMenu(self)
        if self.label.hasSelectedText():
            menu.addAction("Copiar seleção",
                           lambda: QGuiApplication.clipboard().setText(self.label.selectedText()))
        menu.addAction("Copiar mensagem", self.copy_to_clipboard)
        tsv = tables_as_tsv(self.raw_text)
        if tsv:
            menu.addAction("Copiar tabela (para o Excel)",
                           lambda: QGuiApplication.clipboard().setText(tsv))
        blocks = code_blocks(self.raw_text)
        if blocks:
            label = "Copiar código" if len(blocks) == 1 else f"Copiar código ({len(blocks)} blocos)"
            menu.addAction(label, lambda: QGuiApplication.clipboard().setText("\n\n".join(blocks)))
        if self.role == "bot":
            menu.addAction("Reescrever para o cliente", self.rewrite_requested.emit)
            menu.addAction("Enviar por e-mail…", self.email_requested.emit)
        if self.question is not None:  # resposta de verdade (não aviso nem comando)
            menu.addSeparator()
            menu.addAction("Salvar na base de conhecimento…", self.save_requested.emit)
        menu.exec(self.label.mapToGlobal(pos))

    def copy_to_clipboard(self) -> None:
        QGuiApplication.clipboard().setText(self.raw_text)

    def set_text(self, text: str) -> None:
        self.raw_text = text
        self._render()

    def set_privacy(self, on: bool) -> None:
        if on != self.privacy:
            self.privacy = on
            self._render()

    def _render(self) -> None:
        self.label.setText(mask_sensitive(self.raw_text) if self.privacy else self.raw_text)

    def add_actions(self, actions: list) -> None:
        """Botões de ação rápida abaixo da mensagem: [(rótulo, dica, função), ...]."""
        for label, tip, callback in actions:
            btn = QPushButton(label, objectName="QuickAction", toolTip=tip)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, c=callback: c())
            self._meta.insertWidget(self._meta.count() - 1, btn)

    def enable_feedback(self, question: str) -> None:
        """Mostra 👍/👎 abaixo da resposta; `question` é a pergunta que a originou."""
        if self._rate_buttons:
            return
        self.question = question
        for emoji, positive, tip in (("👍", True, "Resposta útil"),
                                     ("👎", False, "Resposta não ajudou")):
            btn = QPushButton(emoji, objectName="RateButton", toolTip=tip)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, p=positive: self._rate(p))
            self._meta.insertWidget(self._meta.count() - 1, btn)
            self._rate_buttons.append(btn)

    def _rate(self, positive: bool) -> None:
        for btn in self._rate_buttons:
            chosen = (btn.text() == "👍") is positive
            btn.setEnabled(False)
            btn.setProperty("chosen", chosen)
            btn.setVisible(chosen)  # deixa só a escolha, como confirmação
        self.rated.emit(positive)

    def update_max_width(self, viewport_width: int) -> None:
        self.label.setMaximumWidth(max(160, int(viewport_width * self.MAX_WIDTH_RATIO)))


class MessageInput(QPlainTextEdit):
    """Campo de texto: Enter envia, Shift+Enter quebra linha, cresce até 5 linhas.

    ↑/↓ na primeira/última linha navegam pelas mensagens já enviadas (como num terminal),
    preservando o rascunho que estava sendo digitado.
    """

    submitted = pyqtSignal()
    image_pasted = pyqtSignal(object)  # QImage colada com Ctrl+V (print de tela)

    MIN_LINES, MAX_LINES = 1, 5
    HISTORY_LIMIT = 50

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("MessageInput")
        self.setPlaceholderText("Descreva o problema…")
        self.setToolTip("Enter envia · Shift+Enter nova linha · ↑/↓ mensagens anteriores")
        self.setTabChangesFocus(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.textChanged.connect(self._adjust_height)
        self._history: list[str] = []
        self._hist_pos = 0       # == len(_history) significa "rascunho atual"
        self._draft = ""
        self.completer: "CompletionPopup | None" = None  # definido pela janela
        self._adjust_height()

    def event(self, e) -> bool:  # noqa: A003
        # Tab normalmente troca o foco; com sugestões abertas, completa
        if e.type() == QEvent.Type.KeyPress and e.key() == Qt.Key.Key_Tab \
                and self.completer is not None and self.completer.isVisible():
            self.completer.accept_current()
            return True
        return super().event(e)

    def remember(self, text: str) -> None:
        if text and (not self._history or self._history[-1] != text):
            self._history.append(text)
            del self._history[:-self.HISTORY_LIMIT]
            self._save_history()
        self._hist_pos, self._draft = len(self._history), ""

    # ↑/↓ entre execuções: últimas mensagens em data/historico_campo.json
    _history_file: Path | None = None

    def set_history_file(self, path: Path | None) -> None:
        """Liga (com o arquivo) ou desliga a lembrança das mensagens entre execuções."""
        self._history_file = path
        if path is None:
            return
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(saved, list):
            merged = [t for t in saved if isinstance(t, str) and t] + self._history
            # repetidas ficam só na ocorrência mais recente (↑ não mostra a mesma 2 vezes)
            unique = list(dict.fromkeys(reversed(merged)))[::-1]
            self._history = unique[-self.HISTORY_LIMIT:]
            self._hist_pos = len(self._history)

    def _save_history(self) -> None:
        if self._history_file is None:
            return
        try:
            self._history_file.parent.mkdir(parents=True, exist_ok=True)
            self._history_file.write_text(json.dumps(self._history, ensure_ascii=False),
                                          encoding="utf-8")
        except OSError:
            log.debug("Não foi possível salvar o histórico do campo", exc_info=True)

    def keyPressEvent(self, e: QKeyEvent) -> None:  # noqa: N802
        popup = self.completer
        if popup is not None and popup.isVisible() and e.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            popup.move_selection(-1 if e.key() == Qt.Key.Key_Up else 1)
            return
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
            e.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self.submitted.emit()
            return
        cursor = self.textCursor()
        if e.key() == Qt.Key.Key_Up and cursor.blockNumber() == 0 and self._hist_pos > 0:
            if self._hist_pos == len(self._history):
                self._draft = self.toPlainText()
            self._hist_pos -= 1
            self._show(self._history[self._hist_pos])
            return
        last_block = cursor.blockNumber() == self.document().blockCount() - 1
        if e.key() == Qt.Key.Key_Down and last_block and self._hist_pos < len(self._history):
            self._hist_pos += 1
            at_draft = self._hist_pos == len(self._history)
            self._show(self._draft if at_draft else self._history[self._hist_pos])
            return
        super().keyPressEvent(e)

    def _show(self, text: str) -> None:
        self.setPlainText(text)
        self.moveCursor(self.textCursor().MoveOperation.End)

    # Ctrl+V com imagem na área de transferência vira anexo, não texto
    def canInsertFromMimeData(self, source) -> bool:  # noqa: N802
        return source.hasImage() or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source) -> None:  # noqa: N802
        if source.hasImage():
            image = source.imageData()
            if isinstance(image, QImage) and not image.isNull():
                self.image_pasted.emit(image)
                return
        super().insertFromMimeData(source)

    def _adjust_height(self) -> None:
        line_h = self.fontMetrics().lineSpacing()
        lines = max(self.MIN_LINES, min(self.MAX_LINES, self.document().size().height()))
        margins = self.contentsMargins().top() + self.contentsMargins().bottom()
        height = int(lines * line_h + margins + 2 * self.document().documentMargin()) + 4
        self.setFixedHeight(max(38, height))


class CompletionPopup(QListWidget):
    """Lista de sugestões acima do campo (comandos e nomes). Tab/clique completa."""

    def __init__(self, input_box: MessageInput, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("CompletionPopup")
        self.input_box = input_box
        self.catalog = completion.Catalog()
        self._items: list[completion.Suggestion] = []
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # o foco fica sempre no campo
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)  # descrições longas viram "…"
        self.setUniformItemSizes(True)
        self.itemClicked.connect(lambda _: self.accept_current())
        input_box.textChanged.connect(self.refresh)
        input_box.completer = self
        self.hide()

    def refresh(self) -> None:
        self._items = completion.suggest(self.input_box.toPlainText(), self.catalog)
        self.clear()
        if not self._items:
            self.hide()
            return
        for s in self._items:
            item = QListWidgetItem(f"{s.label}   —   {s.detail}" if s.detail else s.label)
            item.setToolTip(s.detail)
            self.addItem(item)
        self.setCurrentRow(0)
        self._place()
        self.show()
        self.raise_()

    def _place(self) -> None:
        rows = min(len(self._items), completion.MAX_SUGGESTIONS)
        height = rows * (self.sizeHintForRow(0) or 22) + 2 * self.frameWidth() + 2
        top_left = self.input_box.mapTo(self.parentWidget(), self.input_box.rect().topLeft())
        width = max(self.input_box.width(), 260)
        self.setGeometry(top_left.x(), max(0, top_left.y() - height - 4), width, height)

    def move_selection(self, delta: int) -> None:
        if self.count():
            self.setCurrentRow((self.currentRow() + delta) % self.count())

    def accept_current(self) -> None:
        row = self.currentRow()
        if 0 <= row < len(self._items):
            self.input_box.setPlainText(self._items[row].insert)
            self.input_box.moveCursor(QTextCursor.MoveOperation.End)
            self.input_box.setFocus()  # refresh() roda sozinho e mostra os próximos nomes


# --------------------------------------------------------------------------- #
# Janela principal do chat
# --------------------------------------------------------------------------- #
class ChatWindow(QWidget):
    # Emitido quando a janela vai para a bandeja (o tray mostra um aviso na 1ª vez)
    hidden_to_tray = pyqtSignal()
    settings_requested = pyqtSignal()
    files_dropped = pyqtSignal(list)  # caminhos soltos na janela -> base de conhecimento
    response_ready_hidden = pyqtSignal(str)  # resposta chegou com a janela oculta -> aviso
    zoom_requested = pyqtSignal(int)  # +1 / -1 / 0 (padrão): tamanho da fonte
    save_solution_requested = pyqtSignal(str, str)  # (pergunta, resposta) -> base
    alert_raised = pyqtSignal(str)  # aviso de monitor -> notificação na bandeja
    email_answer_requested = pyqtSignal(str)  # texto da resposta -> bandeja pede destinatário
    online_changed = pyqtSignal(bool, str)  # (online?, texto) -> ícone da bandeja
    privacy_changed = pyqtSignal(bool)  # 🙈 dados ocultos na tela (menu da bandeja acompanha)
    on_top_changed = pyqtSignal(bool)  # 📌 fixar no topo (a bandeja grava a preferência)
    recording_changed = pyqtSignal(bool)  # ⏺ gravação da tela (o menu da bandeja acompanha)
    recording_paused = pyqtSignal(bool)  # ⏸ (o menu da bandeja troca para "Continuar")
    recording_notice = pyqtSignal(str)  # aviso na bandeja (o chat fica escondido enquanto grava)
    # Sinais internos para a thread do worker (conexão enfileirada)
    _request = pyqtSignal(str, object)  # (texto, lista de PNGs anexados)
    _reset_request = pyqtSignal()
    _warmup_request = pyqtSignal()
    _refresh_request = pyqtSignal()
    _monitor_request = pyqtSignal()
    _agent_changed = pyqtSignal(object)

    DEFAULT_SIZE = QSize(420, 620)

    def __init__(self, agent: SupportAgent, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(APP_DISPLAY_NAME)
        self.setWindowIcon(theme.create_app_icon())
        self.setMinimumSize(340, 420)
        self.resize(self.DEFAULT_SIZE)

        self._busy = False
        self._stop_requested = False
        self._last_question: str | None = None
        self._streaming_bubble: MessageBubble | None = None
        self.setAcceptDrops(True)
        self._positioned = False
        self._bubbles: list[MessageBubble] = []
        self._privacy = False
        self._at_bottom = True
        self._agent_ref = agent  # só para ler as configurações do ditado
        self._dictation_job: DictationJob | None = None

        self._build_ui()
        self._setup_worker(agent)
        self._setup_shortcuts()

        self._typing_timer = QTimer(self, interval=400)
        self._typing_timer.timeout.connect(self._animate_typing)
        self._typing_dots = 0
        self._typing_text = "SupAux está digitando"

        self.add_message(WELCOME_MESSAGE, "bot")

    # ---------------------------- construção ----------------------------- #
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Cabeçalho
        header = QFrame(objectName="Header")
        h = QHBoxLayout(header)
        h.setContentsMargins(14, 10, 8, 10)
        avatar = QLabel()
        avatar.setPixmap(theme.create_app_icon().pixmap(32, 32))
        avatar.setStyleSheet("background: transparent;")
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(QLabel("SupAux", objectName="HeaderTitle"))
        self.status_label = QLabel(objectName="HeaderSubtitle")
        # Textos longos (ex.: motivo do modo offline) são cortados em vez de alargar a janela
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        titles.addWidget(self.status_label)
        h.addWidget(avatar)
        h.addSpacing(6)
        h.addLayout(titles, 1)
        self.privacy_label = QLabel("🙈", toolTip="Dados pessoais ocultos na tela "
                                                 "(Ctrl+Shift+O para mostrar)")
        self.privacy_label.setStyleSheet("background: transparent; font-size: 14pt;")
        self.privacy_label.hide()
        h.addWidget(self.privacy_label)
        clear_btn = QPushButton("⟲", objectName="IconButton", toolTip="Nova conversa (Ctrl+L)")
        clear_btn.clicked.connect(self.clear_conversation)
        export_btn = QPushButton("⤓", objectName="IconButton", toolTip="Exportar conversa (Ctrl+S)")
        export_btn.clicked.connect(self.export_conversation)
        settings_btn = QPushButton("⚙", objectName="IconButton", toolTip="Configurações")
        settings_btn.clicked.connect(self.settings_requested)
        self.pin_btn = QPushButton("📌", objectName="IconButton", checkable=True,
                                   toolTip="Manter a janela sempre por cima das outras")
        self.pin_btn.toggled.connect(self._on_pin_toggled)
        for b in (self.pin_btn, clear_btn, export_btn, settings_btn):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet("font-size: 14pt;")
            h.addWidget(b)
        root.addWidget(header)

        # Localizar na conversa (Ctrl+F)
        self.find_bar = QFrame(objectName="FindBar")
        fb = QHBoxLayout(self.find_bar)
        fb.setContentsMargins(8, 4, 8, 4)
        self.find_input = QLineEdit(placeholderText="Localizar na conversa…")
        self.find_input.textChanged.connect(lambda _: self.find_next(restart=True))
        self.find_input.returnPressed.connect(self.find_next)
        self.find_input.installEventFilter(self)
        self.find_count = QLabel(objectName="HintLabel")
        prev_btn = QPushButton("↑", objectName="IconButton", toolTip="Anterior (Shift+Enter)")
        prev_btn.clicked.connect(lambda: self.find_next(backwards=True))
        next_btn = QPushButton("↓", objectName="IconButton", toolTip="Próximo (Enter)")
        next_btn.clicked.connect(self.find_next)
        close_btn = QPushButton("✕", objectName="IconButton", toolTip="Fechar (Esc)")
        close_btn.clicked.connect(self.close_find)
        fb.addWidget(self.find_input, 1)
        fb.addWidget(self.find_count)
        for b in (prev_btn, next_btn, close_btn):
            fb.addWidget(b)
        self.find_bar.hide()
        self._find_pos = -1
        self._found: MessageBubble | None = None
        root.addWidget(self.find_bar)

        # Mensagens
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        container = QWidget(objectName="MessagesContainer")
        self.messages_layout = QVBoxLayout(container)
        self.messages_layout.setContentsMargins(0, 10, 0, 10)
        self.messages_layout.setSpacing(2)
        self.messages_layout.addStretch(1)
        self.typing_label = QLabel(objectName="TypingLabel")
        self.typing_label.hide()
        self.messages_layout.addWidget(self.typing_label)
        self.scroll.setWidget(container)
        # Acompanha o fim da conversa só se o analista já estava no fim; lendo mais
        # acima, aparece o botão "↓ Novas mensagens" em vez de pular de posição
        bar_v = self.scroll.verticalScrollBar()
        bar_v.valueChanged.connect(self._on_scrolled)
        bar_v.rangeChanged.connect(self._on_content_grew)
        root.addWidget(self.scroll, 1)
        self.new_messages_btn = QPushButton("↓ Novas mensagens", self.scroll,
                                            objectName="NewMessagesButton")
        self.new_messages_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_messages_btn.clicked.connect(self.scroll_to_bottom)
        self.new_messages_btn.hide()

        # Barra de entrada
        bar = QFrame(objectName="InputBar")
        b = QHBoxLayout(bar)
        b.setContentsMargins(10, 10, 10, 10)
        b.setSpacing(8)
        self.input = MessageInput()
        self.input.submitted.connect(self.send_message)
        self.input.textChanged.connect(self._update_send_state)
        self.input.image_pasted.connect(self.attach_image)
        self.completer = CompletionPopup(self.input, self)
        self.send_btn = QPushButton("➤", objectName="SendButton", toolTip="Enviar (Enter)")
        self.send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_btn.clicked.connect(self._on_send_clicked)
        capture_btn = QPushButton("📷", objectName="IconButton",
                                  toolTip="Capturar uma área da tela e anexar (print do erro)")
        capture_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        capture_btn.clicked.connect(self.capture_screen)
        self._selector = None
        self.record_btn = QPushButton("⏺", objectName="IconButton",
                                      toolTip="Gravar a tela em vídeo (clique de novo para parar)")
        self.record_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.record_btn.clicked.connect(self.toggle_recording)
        self.record_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.record_btn.customContextMenuRequested.connect(self._record_menu)
        self.recorder = ScreenRecorder(parent=self)
        self.recorder.elapsed.connect(self._on_recording_elapsed)
        self.recorder.paused_changed.connect(self._on_recording_paused)
        self.pause_btn = QPushButton("⏸", objectName="IconButton",
                                     toolTip="Pausar a gravação (para digitar uma senha, por exemplo)")
        self.pause_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pause_btn.clicked.connect(self.recorder.toggle_pause)
        self.pause_btn.hide()  # só aparece enquanto grava
        self.recorder.finished.connect(self._on_recording_finished)
        self.recorder.failed.connect(self._on_recording_failed)
        self.mic_btn = QPushButton("🎤", objectName="IconButton",
                                   toolTip="Ditar por voz (clique de novo para parar e transcrever)")
        self.mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mic_btn.clicked.connect(self.toggle_dictation)
        self.voice = VoiceRecorder(parent=self)
        self.voice.elapsed.connect(lambda sec: self.mic_btn.setText(f"⏹ {sec}s"))
        self.voice.finished.connect(self._on_voice_recorded)
        self.voice.failed.connect(self._on_voice_failed)
        b.addWidget(capture_btn, alignment=Qt.AlignmentFlag.AlignBottom)
        b.addWidget(self.record_btn, alignment=Qt.AlignmentFlag.AlignBottom)
        b.addWidget(self.pause_btn, alignment=Qt.AlignmentFlag.AlignBottom)
        b.addWidget(self.mic_btn, alignment=Qt.AlignmentFlag.AlignBottom)
        b.addWidget(self.input, 1)
        b.addWidget(self.send_btn, alignment=Qt.AlignmentFlag.AlignBottom)

        # Faixa de anexos (prints colados com Ctrl+V), acima da barra de entrada
        self.attachments_bar = QFrame(objectName="InputBar")
        a = QHBoxLayout(self.attachments_bar)
        a.setContentsMargins(12, 6, 10, 0)
        self.attachments_label = QLabel(objectName="HintLabel")
        self.attachments_label.setWordWrap(True)
        clear_attachments = QPushButton("✕", objectName="IconButton", toolTip="Remover anexos")
        clear_attachments.clicked.connect(self.clear_attachments)
        a.addWidget(self.attachments_label, 1)
        a.addWidget(clear_attachments)
        self.attachments_bar.hide()
        root.addWidget(self.attachments_bar)
        root.addWidget(bar)
        self._pending_images: list[bytes] = []

        self._online = True
        self._status_text = "Iniciando…"
        self._set_status(self._status_text, theme.TEXT_MUTED)
        self._update_send_state()

    def _setup_worker(self, agent: SupportAgent) -> None:
        self._thread = QThread(self)
        self._thread.setObjectName("AgentWorkerThread")
        self._worker = AgentWorker(agent)
        self._worker.moveToThread(self._thread)
        self._request.connect(self._worker.process)
        self._reset_request.connect(self._worker.reset)
        self._warmup_request.connect(self._worker.warmup)
        self._refresh_request.connect(self._worker.refresh_knowledge_base)
        self._monitor_request.connect(self._worker.check_monitors)
        self._worker.alert.connect(self._on_alert)
        self._worker.notice.connect(lambda text: self.add_message(text, "bot"))
        self._worker.catalog_ready.connect(self._set_catalog)
        self._worker.status_changed.connect(self._on_status_changed)
        self._worker.progress.connect(self._on_progress)
        self._worker.partial.connect(self._on_partial)
        self._worker.confirmation_needed.connect(self._confirm_email)
        self._agent_changed.connect(self._worker.set_agent)
        self._worker.response_ready.connect(self._on_response)
        self._worker.error.connect(self._on_error)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.start()
        self._warmup_request.emit()  # indexa a base em segundo plano

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Esc"), self, activated=self._on_escape)
        QShortcut(QKeySequence("Ctrl+L"), self, activated=self.clear_conversation)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.open_find)
        QShortcut(QKeySequence("Ctrl+Shift+O"), self, activated=self.toggle_privacy)
        QShortcut(QKeySequence("F1"), self, activated=lambda: self.run_command("/ajuda", "/ajuda"))
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.export_conversation)
        for keys, delta in (("Ctrl++", 1), ("Ctrl+=", 1), ("Ctrl+-", -1), ("Ctrl+0", 0)):
            QShortcut(QKeySequence(keys), self, activated=lambda d=delta: self.zoom_requested.emit(d))

    # ------------------------------ ações -------------------------------- #
    @pyqtSlot()
    def send_message(self) -> None:
        text = self.input.toPlainText().strip()
        images, self._pending_images = self._pending_images, []
        if (not text and not images) or self._busy:
            self._pending_images = images
            return
        self._refresh_attachments()
        self.input.remember(text)
        self._last_question = text or "[print de tela]"
        self.input.clear()
        label = f"🖼 {len(images)} imagem(ns) anexada(s)" if images else ""
        self.scroll_to_bottom()
        self.add_message("\n".join(filter(None, [text, label])), "user")
        self._set_busy(True)
        self._request.emit(text, images)

    # ------------------------------ anexos ------------------------------- #
    def attach_image(self, image) -> None:
        """Anexa um print (QImage) à próxima mensagem, reduzido para economizar tokens."""
        if len(self._pending_images) >= MAX_ATTACHED_IMAGES:
            self.add_message(f"*Máximo de {MAX_ATTACHED_IMAGES} imagens por mensagem.*", "bot")
            return
        data = image_to_png(image)
        if data:
            self._pending_images.append(data)
            self._refresh_attachments()
            self.input.setFocus()

    @pyqtSlot()
    def clear_attachments(self) -> None:
        self._pending_images = []
        self._refresh_attachments()

    def _refresh_attachments(self) -> None:
        n = len(self._pending_images)
        self.attachments_bar.setVisible(n > 0)
        what = "1 imagem anexada" if n == 1 else f"{n} imagens anexadas"
        self.attachments_label.setText(f"🖼 {what} · vai para a IA sem mascaramento de dados")
        self.attachments_label.setToolTip(
            "Enviadas junto com a próxima mensagem. O mascaramento de CPF, e-mail etc. "
            "vale só para texto: evite prints com dados pessoais.")
        self._update_send_state()

    def set_agent(self, agent: SupportAgent) -> None:
        """Troca o backend (ex.: após mudar o modelo). Aplicado na thread do worker,
        depois de qualquer mensagem em andamento; a conversa recomeça do zero."""
        self._agent_ref = agent
        self._agent_changed.emit(agent)
        self.add_message("*Configurações aplicadas. Nova conversa iniciada.*", "bot")

    def run_command(self, command: str, display: str) -> None:
        """Envia `command` ao agente mostrando só `display` como mensagem do usuário."""
        if self._busy:
            self.add_message("*Aguarde a resposta atual terminar e tente de novo.*", "bot")
            return
        self._last_question = command
        self.scroll_to_bottom()
        self.add_message(display, "user")
        self._set_busy(True)
        self._request.emit(command, [])

    def rewrite_for_client(self, text: str) -> None:
        self.run_command(f"/para-cliente {text}", "✉ Reescrever a resposta para o cliente")

    # ----------------------------- rolagem -------------------------------- #
    def _on_scrolled(self, value: int) -> None:
        bar_v = self.scroll.verticalScrollBar()
        self._at_bottom = value >= bar_v.maximum() - 40
        if self._at_bottom:
            self.new_messages_btn.hide()

    def _on_content_grew(self, _min: int, maximum: int) -> None:
        if self._at_bottom:
            self.scroll.verticalScrollBar().setValue(maximum)
        else:
            self._place_new_messages_button()
            self.new_messages_btn.show()
            self.new_messages_btn.raise_()

    def scroll_to_bottom(self) -> None:
        self._at_bottom = True
        bar_v = self.scroll.verticalScrollBar()
        bar_v.setValue(bar_v.maximum())
        self.new_messages_btn.hide()

    def _place_new_messages_button(self) -> None:
        btn = self.new_messages_btn
        btn.adjustSize()
        x = (self.scroll.width() - btn.width()) // 2
        btn.move(max(0, x), self.scroll.height() - btn.height() - 12)

    # ------------------------ privacidade na tela -------------------------- #
    def set_privacy(self, on: bool) -> None:
        """🙈 Mascara CPF, e-mail, telefone e cartões nas mensagens (copiar continua real)."""
        if on == self._privacy:
            return
        self._privacy = on
        for bubble in self._bubbles:
            try:
                bubble.set_privacy(on)
            except RuntimeError:  # mensagem já apagada
                pass
        self.privacy_label.setVisible(on)
        self.privacy_changed.emit(on)

    def toggle_privacy(self) -> None:
        self.set_privacy(not self._privacy)

    def add_message(self, text: str, role: str) -> MessageBubble:
        bubble = MessageBubble(text, role)
        if self._privacy:
            bubble.set_privacy(True)
        bubble.update_max_width(self.scroll.viewport().width())
        # Insere antes do indicador de "digitando"
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, bubble)
        self._bubbles.append(bubble)
        if role == "bot":
            bubble.rewrite_requested.connect(lambda b=bubble: self.rewrite_for_client(b.raw_text))
            bubble.email_requested.connect(
                lambda b=bubble: self.email_answer_requested.emit(b.raw_text))
        return bubble

    @pyqtSlot()
    def clear_conversation(self) -> None:
        if self._busy:
            return
        for bubble in self._bubbles:
            bubble.deleteLater()
        self._bubbles.clear()
        self._found, self._find_pos = None, -1
        self._reset_request.emit()
        self.add_message(WELCOME_MESSAGE, "bot")
        self.input.setFocus()

    @pyqtSlot(str)
    def _on_partial(self, text: str) -> None:
        if not self._busy:
            return  # resposta já finalizada; parcial atrasado é descartado
        if self._streaming_bubble is None:
            self.typing_label.hide()
            self._streaming_bubble = self.add_message(text, "bot")
        else:
            self._streaming_bubble.set_text(text)

    @pyqtSlot(str)
    def _on_response(self, text: str) -> None:
        bubble, self._streaming_bubble = self._streaming_bubble, None
        self._set_busy(False)
        if bubble is not None:
            bubble.set_text(text)  # texto final completo substitui o parcial
        else:
            bubble = self.add_message(text, "bot")
        question = self._last_question
        if question and not question.startswith("/"):  # avalia respostas, não comandos
            bubble.enable_feedback(question)
            bubble.rated.connect(lambda positive, b=bubble: self._on_rated(b, positive))
            bubble.save_requested.connect(
                lambda b=bubble: self.save_solution_requested.emit(b.question or "", b.raw_text))
        bubble.add_actions(self._quick_actions(question or "", bubble))
        if not self.isVisible() or self.isMinimized():
            self.response_ready_hidden.emit(text)

    def _quick_actions(self, question: str, bubble: MessageBubble) -> list:
        """Próximos passos prováveis, como botões abaixo da resposta."""
        cmd = question.strip().split(" ", 1)[0].lower()
        is_table = "\n|---" in bubble.raw_text or "|---|" in bubble.raw_text
        actions = []
        if cmd in ("/sql", "/rodar", "/tabelas", "/tabela") and is_table:
            actions.append(("📄 Exportar", "Salvar este resultado em planilha Excel",
                            lambda: self.run_command("/exportar", "📄 Exportar o resultado")))
            if cmd == "/sql":
                actions.append(("💾 Salvar consulta", "Guardar este SELECT como consulta salva",
                                self._ask_save_query))
            if cmd in ("/sql", "/rodar"):
                target = "" if cmd == "/sql" else question.strip().split(" ", 1)[1:]
                explain = "/explicar-sql" + (f" {target[0]}" if target else "")
                actions.append(("🔍 Explicar", "O que a consulta faz e se pode ficar lenta",
                                lambda c=explain: self.run_command(c, "🔍 Explicar a consulta")))
        elif not cmd.startswith("/") and question:
            actions.append(("✉ Para o cliente", "Reescrever esta resposta para enviar ao cliente",
                            lambda b=bubble: self.rewrite_for_client(b.raw_text)))
            for name in self._clients_in(question):
                actions.append((f"📝 Notas: {name}", f"Ver as notas e conversas de {name}",
                                lambda n=name: self.run_command(f"/cliente {n}",
                                                                f"📝 Notas de {n}")))
        return actions

    def _clients_in(self, text: str, limit: int = 2) -> list[str]:
        """Clientes com notas citados na pergunta (sem diferenciar acentos/maiúsculas)."""
        names = [name for name, _ in self.completer.catalog.args.get("/cliente", [])]
        return find_clients(text, names, limit)

    def _ask_save_query(self) -> None:
        name, ok = QInputDialog.getText(self, "Salvar consulta",
                                        "Nome da consulta (letras minúsculas, números e _):")
        if ok and name.strip():
            name = name.strip().lower().replace(" ", "_")
            self.run_command(f"/salvar-consulta {name}", f"💾 Salvar a consulta como {name}")

    def _on_rated(self, bubble: MessageBubble, positive: bool) -> None:
        record_feedback(bubble.question or "", bubble.raw_text, positive)

    @pyqtSlot(str)
    def _on_error(self, text: str) -> None:
        bubble, self._streaming_bubble = self._streaming_bubble, None
        if bubble is not None:
            self._bubbles.remove(bubble)
            bubble.deleteLater()
        self._set_busy(False)
        self.add_message(f"⚠ Não foi possível processar a solicitação: {text}", "error")

    # ------------------------- exportar conversa ------------------------- #
    def conversation_markdown(self) -> str:
        names = {"user": "Você", "bot": "SupAux", "error": "Erro"}
        parts = [f"# Conversa SupAux — {datetime.now():%d/%m/%Y %H:%M}\n"]
        for b in self._bubbles:
            parts.append(f"### {names.get(b.role, b.role)} — {b.created_at:%H:%M}\n\n{b.raw_text}\n")
        return "\n".join(parts)

    def conversation_html(self) -> str:
        names = {"user": "Usuário", "bot": "SupAux", "error": "Erro"}
        entries = [(f"{b.created_at:%d/%m/%Y %H:%M:%S}", names.get(b.role, b.role), b.raw_text)
                   for b in self._bubbles]
        return conversation_export.to_html(entries, datetime.now())

    @pyqtSlot()
    def export_conversation(self) -> None:
        default = f"conversa_supaux_{datetime.now():%Y%m%d_%H%M}.html"
        path, _ = QFileDialog.getSaveFileName(
            self, "Exportar conversa", default,
            "Página HTML (*.html);;Markdown (*.md);;Texto (*.txt)")
        if not path:
            return
        body = (self.conversation_html() if path.lower().endswith((".html", ".htm"))
                else self.conversation_markdown())
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)
        except OSError as exc:
            QMessageBox.warning(self, "Exportar conversa", f"Não foi possível salvar: {exc}")
            return
        self.add_message(f"*Conversa exportada para `{path}`.*", "bot")

    # ------------------------ arrastar e soltar ------------------------ #
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls() and any(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if not paths:
            return
        event.acceptProposedAction()
        # Prints soltos na janela viram anexo da mensagem; o resto vai para a base
        pictures = [p for p in paths if p.lower().endswith(IMAGE_EXTENSIONS)]
        for path in pictures:
            image = QImage(path)
            if not image.isNull():
                self.attach_image(image)
        documents = [p for p in paths if p not in pictures]
        # Arquivos .log são analisados (não vão para a base): é o que se quer no atendimento
        log_files = [p for p in documents if p.lower().endswith(".log")]
        if log_files:
            self.analyze_log(log_files[0])
            if len(log_files) > 1:
                self.add_message("*Analiso um log por vez: arraste os outros depois.*", "bot")
        documents = [p for p in documents if p not in log_files]
        # XML de NF-e/NFC-e é lido pelo /xml; os outros .xml continuam indo para a base
        nfe_files = [p for p in documents if p.lower().endswith(".xml") and _is_nfe_xml(p)]
        if nfe_files:
            self.read_nfe_xml(nfe_files[0])
            if len(nfe_files) > 1:
                self.add_message("*Leio um XML de nota por vez: arraste os outros depois.*", "bot")
        documents = [p for p in documents if p not in nfe_files]
        if documents:
            self.files_dropped.emit(documents)

    # --------------------------- estado visual --------------------------- #
    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._stop_requested = False
        if busy:
            self._typing_dots = 0
            self._typing_text = "SupAux está digitando"
            self._animate_typing()
            self.typing_label.show()
            self._typing_timer.start()
            self._set_status("Pensando…", theme.ACCENT)
        else:
            self._typing_timer.stop()
            self.typing_label.hide()
            self._show_idle_status()
            self.input.setFocus()
        self._update_send_state()

    def _animate_typing(self) -> None:
        self._typing_dots = self._typing_dots % 3 + 1
        self.typing_label.setText(self._typing_text + "." * self._typing_dots)

    @pyqtSlot(str)
    def _on_progress(self, text: str) -> None:
        if self._busy:
            self._typing_text = text
            self._animate_typing()
            self.typing_label.show()  # volta a aparecer se o streaming já tinha começado

    @pyqtSlot(str, bool)
    def _on_status_changed(self, text: str, online: bool) -> None:
        self._status_text, self._online = text, online
        self.online_changed.emit(online, text)
        if not self.voice.recording and self._dictation_job is None:
            self._reset_mic()
        if not self._busy:
            self._show_idle_status()

    def _show_idle_status(self) -> None:
        self._set_status(self._status_text, theme.SUCCESS if self._online else theme.WARNING)
        self.status_label.setToolTip(self._status_text)

    @pyqtSlot(object)
    def _confirm_email(self, request: ConfirmationRequest) -> None:
        """Pré-visualiza o e-mail (ou o chamado) e pede confirmação explícita (thread da GUI)."""
        draft = request.draft
        self.show_and_raise()
        if isinstance(draft, TicketDraft):
            request.answer(self._confirm_ticket(draft))
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Confirmar envio de e-mail")
        box.setText(f"<b>Enviar este e-mail?</b><br><br>"
                    f"<b>Para:</b> {html.escape(', '.join(draft.to))}<br>"
                    f"<b>Assunto:</b> {html.escape(draft.subject)}")
        box.setTextFormat(Qt.TextFormat.RichText)
        details = draft.body
        if draft.attachment_name:
            details += f"\n\n[Anexo: {draft.attachment_name}]\n\n{draft.attachment_text or ''}"
        attached = getattr(draft, "attachment_path", None)
        if attached:
            size = Path(attached).stat().st_size if Path(attached).exists() else 0
            box.setInformativeText(f"📎 Anexo: {Path(attached).name} "
                                   f"({recordings.describe_size(size)}). Confira se o vídeo não "
                                   "mostra dados de clientes.")
        box.setDetailedText(details)
        send = box.addButton("Enviar", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(send)
        box.exec()
        request.answer(box.clickedButton() is send)

    def _confirm_ticket(self, draft: TicketDraft) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Confirmar abertura de chamado")
        client = f"<b>Cliente:</b> {html.escape(draft.client)}<br>" if draft.client else ""
        box.setText(f"<b>Abrir este chamado?</b><br><br><b>Título:</b> {html.escape(draft.title)}"
                    f"<br>{client}<b>Sistema:</b> {html.escape(draft.url)}")
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setDetailedText(draft.description)
        send = box.addButton("Abrir chamado", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(send)
        box.exec()
        return box.clickedButton() is send

    @property
    def is_busy(self) -> bool:
        return self._busy

    def refresh_knowledge_base(self) -> None:
        """Pede ao worker uma reindexação silenciosa (fica na fila atrás de uma resposta)."""
        self._refresh_request.emit()

    def check_monitors(self) -> None:
        """Pede ao worker para rodar os monitores (não compete com uma resposta em curso)."""
        if not self._busy:
            self._monitor_request.emit()

    @pyqtSlot(str)
    def _on_alert(self, text: str) -> None:
        self.add_message(text, "bot")
        self.alert_raised.emit(text)

    def reindex(self) -> None:
        """Reindexa a base de conhecimento (menu da bandeja)."""
        self.show_and_raise()
        self.input.setPlainText("/reindexar")
        self.send_message()

    def _set_status(self, text: str, color: str) -> None:
        self.status_label.setText(f'<span style="color:{color}">●</span> {text}')

    def _update_send_state(self) -> None:
        if self._busy:  # enquanto responde, o botão vira "Parar"
            self.send_btn.setText("■")
            self.send_btn.setToolTip("Parar a resposta")
            self.send_btn.setEnabled(not self._stop_requested)
        else:
            self.send_btn.setText("➤")
            self.send_btn.setToolTip("Enviar (Enter)")
            self.send_btn.setEnabled(bool(self.input.toPlainText().strip())
                                     or bool(getattr(self, "_pending_images", None)))

    @pyqtSlot()
    def _on_send_clicked(self) -> None:
        if self._busy:
            self.stop_response()
        else:
            self.send_message()

    @pyqtSlot()
    def stop_response(self) -> None:
        if self._busy and not self._stop_requested:
            self._stop_requested = True
            self._worker.cancel_current()
            self._typing_text = "Interrompendo"
            self._update_send_state()

    # ---------------------- mostrar / ocultar (tray) ---------------------- #
    def show_and_raise(self) -> None:
        """Faz a janela 'saltar' para frente, mesmo se estava oculta ou minimizada."""
        if not self._positioned:
            self._move_near_tray()
            self._positioned = True
        self.setWindowState(
            (self.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive
        )
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()

    # ------------------------- localizar (Ctrl+F) ------------------------ #
    def open_find(self) -> None:
        self.find_bar.show()
        self.find_input.setFocus()
        self.find_input.selectAll()

    def close_find(self) -> None:
        self._highlight(None)
        self.find_bar.hide()
        self.find_count.clear()
        self.input.setFocus()

    def find_next(self, backwards: bool = False, restart: bool = False) -> None:
        """Vai para a próxima mensagem que contém o texto (sem diferenciar acentos)."""
        term = _fold(self.find_input.text().strip())
        if not term:
            self._highlight(None)
            self.find_count.clear()
            return
        matches = [i for i, b in enumerate(self._bubbles) if term in _fold(b.raw_text)]
        if not matches:
            self._highlight(None)
            self.find_count.setText("0 de 0")
            return
        if restart or self._find_pos not in matches:
            # começa pela mais recente (a conversa é lida de baixo para cima)
            pos = matches[-1] if restart or backwards else matches[0]
        else:
            k = matches.index(self._find_pos) + (-1 if backwards else 1)
            pos = matches[k % len(matches)]
        self._find_pos = pos
        self.find_count.setText(f"{matches.index(pos) + 1} de {len(matches)}")
        bubble = self._bubbles[pos]
        self._highlight(bubble)
        self.scroll.ensureWidgetVisible(bubble)

    def _highlight(self, bubble: "MessageBubble | None") -> None:
        for b in (self._found, bubble):
            if b is not None:
                try:
                    b.label.setProperty("found", b is bubble)
                    b.label.style().unpolish(b.label)
                    b.label.style().polish(b.label)
                except RuntimeError:  # mensagem já apagada (nova conversa)
                    pass
        self._found = bubble

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.find_input and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self.close_find()
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and \
                    event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.find_next(backwards=True)
                return True
        return super().eventFilter(obj, event)

    # ---------------------------- captura de tela ------------------------ #
    def capture_screen(self) -> None:
        """Esconde o chat, deixa o analista recortar uma área da tela e anexa o print."""
        if self._selector is not None:
            return
        self.hide()
        QTimer.singleShot(300, self._start_capture)  # dá tempo de a janela sumir da tela

    def _start_capture(self) -> None:
        grabbed = grab_screen_under_cursor()
        if grabbed is None:
            self.show_and_raise()
            self.add_message("⚠ Não foi possível capturar a tela neste sistema. Use a tecla "
                             "Print Screen e cole com Ctrl+V.", "error")
            return
        selector = RegionSelector(*grabbed)
        selector.captured.connect(self._on_captured)
        selector.cancelled.connect(self.show_and_raise)
        selector.destroyed.connect(lambda: setattr(self, "_selector", None))
        self._selector = selector
        selector.show()
        selector.activateWindow()

    def _on_captured(self, image) -> None:
        self.show_and_raise()
        self.attach_image(image)

    # --------------------------- gravação da tela ------------------------ #
    @pyqtSlot()
    def toggle_recording(self) -> None:
        if self.recorder.recording:
            self.stop_recording()
        else:
            self.start_recording()

    @pyqtSlot()
    def start_recording(self) -> None:
        """Esconde o chat e começa a gravar a tela onde está o mouse."""
        if self.recorder.recording:
            return
        self.hide()
        QTimer.singleShot(300, self._begin_recording)  # o chat some antes do primeiro quadro

    def _record_menu(self, pos) -> None:
        if self.recorder.recording:
            return
        menu = QMenu(self)
        menu.addAction("Gravar a tela inteira", self.start_recording)
        menu.addAction("Gravar só uma janela…", self.start_window_recording)
        menu.exec(self.record_btn.mapToGlobal(pos))

    @pyqtSlot()
    def start_window_recording(self) -> None:
        """Pergunta qual janela gravar (o resto da área de trabalho fica fora do vídeo)."""
        if self.recorder.recording:
            return
        windows = capturable_windows(exclude=self.windowTitle())
        if not windows:
            self.show_and_raise()
            self.add_message("⚠ Este sistema não permite gravar uma janela sozinha. Use "
                             "**Gravar a tela inteira** (e a pausa ⏸ quando aparecerem dados "
                             "que não devem ir para o vídeo).", "error")
            return
        names = [w.description().strip() for w in windows]
        self.show_and_raise()
        name, ok = QInputDialog.getItem(self, "Gravar só uma janela",
                                        "Qual janela gravar? O resto da tela fica fora do vídeo.",
                                        names, 0, False)
        if not ok:
            return
        window = windows[names.index(name)]
        self.hide()
        QTimer.singleShot(300, lambda: self._begin_recording(window))

    def _begin_recording(self, window=None) -> None:
        if self.recorder.start(window=window) is None:
            return  # o motivo chega pelo sinal failed
        self.record_btn.setText("⏹ 0:00")
        self.record_btn.setToolTip("Parar a gravação da tela")
        self.pause_btn.show()
        self.recording_changed.emit(True)
        minutes = self.recorder.max_seconds // 60
        what = f"a janela “{self.recorder.target}”" if self.recorder.target else "a tela"
        self.recording_notice.emit(f"⏺ Gravando {what} (até {minutes} min). No menu da bandeja: "
                                   "\"Pausar gravação\" antes de digitar senhas ou abrir dados de "
                                   "clientes, e \"Parar gravação da tela\" para terminar.")

    @pyqtSlot()
    def stop_recording(self) -> None:
        if self.recorder.recording:
            self.record_btn.setText("⏳")
            self.recorder.stop()

    @pyqtSlot()
    def toggle_recording_pause(self) -> None:
        self.recorder.toggle_pause()

    def _on_recording_elapsed(self, seconds: int) -> None:
        if not self.record_btn.text().startswith("⏳"):
            paused = " ⏸" if self.recorder.paused else ""
            self.record_btn.setText(f"⏹ {seconds // 60}:{seconds % 60:02d}{paused}")

    def _on_recording_paused(self, paused: bool) -> None:
        self.pause_btn.setText("▶" if paused else "⏸")
        self.pause_btn.setToolTip("Continuar a gravação no mesmo vídeo" if paused else
                                  "Pausar a gravação (para digitar uma senha, por exemplo)")
        self._on_recording_elapsed(self.recorder.seconds)
        self.recording_paused.emit(paused)

    def _recording_ended(self) -> None:
        self.record_btn.setText("⏺")
        self.pause_btn.hide()
        self.pause_btn.setText("⏸")
        self.record_btn.setToolTip("Gravar a tela em vídeo (clique de novo para parar)")
        self.recording_changed.emit(False)
        self.show_and_raise()

    def _on_recording_finished(self, path: str, seconds: int, size: int, auto: bool) -> None:
        self._recording_ended()
        file = Path(path)
        limit = f" (parou sozinha no limite de {self.recorder.max_seconds // 60} min)" if auto else ""
        if self.recorder.target:
            limit += f" · só a janela “{self.recorder.target}”"
        if self.recorder.window_lost:
            limit += " (a janela foi fechada e a gravação parou ali)"
        pauses = self.recorder.last_pauses
        if pauses:
            limit += f" · {pauses} pausa(s), trechos pausados ficaram fora do vídeo"
        self.add_message(
            f"🎬 **Gravação salva**{limit}: [{file.name}]({_file_link(file)}) "
            f"· {recordings.describe(seconds, size)} · "
            f"[abrir a pasta]({_file_link(file.parent)})\n\n"
            "O vídeo fica só neste computador. Ele mostra tudo o que estava na tela: confira se "
            "não aparecem dados de clientes antes de enviar a alguém. Para mandar por e-mail: "
            "`/gravacoes enviar 1 cliente@empresa.com` (a nº 1 é sempre a mais recente).", "bot")

    def _on_recording_failed(self, message: str) -> None:
        self._recording_ended()
        self.add_message(f"⚠ {message}", "error")

    def read_nfe_xml(self, path: str) -> None:
        """Pede ao agente a leitura do XML de uma NF-e/NFC-e arrastado para a janela."""
        path = str(Path(path))
        self.show_and_raise()
        self.run_command(f'/xml "{path}"', f"🧾 Ler o XML {Path(path).name}")

    def analyze_log(self, path: str) -> None:
        """Pede ao agente a análise de um arquivo de log (arrastado ou escolhido no menu)."""
        path = str(Path(path))  # arrastar entrega C:/...; no Windows vira C:\...
        self.show_and_raise()
        self.run_command(f'/log "{path}"', f"📄 Analisar o log {Path(path).name}")

    def set_on_top(self, on: bool) -> None:
        """Liga/desliga 'sempre no topo' sem esconder a janela se ela estiver aberta."""
        if self.pin_btn.isChecked() != on:
            self.pin_btn.blockSignals(True)
            self.pin_btn.setChecked(on)
            self.pin_btn.blockSignals(False)
        if bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint) == on:
            return
        visible = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, on)  # esconde a janela
        if visible:
            self.show()

    def _on_pin_toggled(self, on: bool) -> None:
        self.pin_btn.setToolTip("Desafixar (voltar ao normal)" if on
                                else "Manter a janela sempre por cima das outras")
        self.set_on_top(on)
        self.on_top_changed.emit(on)

    def ask_about(self, text: str) -> None:
        """Abre o chat com `text` citado no campo, pronto para completar a pergunta."""
        self.show_and_raise()
        fence = "~~~" if "```" in text else "```"
        self.input.setPlainText(f"Me ajude com isto:\n{fence}\n{text}\n{fence}\n")
        self.input.moveCursor(QTextCursor.MoveOperation.End)

    def toggle_visibility(self) -> None:
        if self.isVisible() and not self.isMinimized() and self.isActiveWindow():
            self.hide_to_tray()
        else:
            self.show_and_raise()

    def _set_catalog(self, catalog) -> None:
        self.completer.catalog = catalog
        if self.completer.isVisible():
            self.completer.refresh()

    def _on_escape(self) -> None:
        if self.completer.isVisible():  # Esc com sugestões abertas só fecha a lista
            self.completer.hide()
            return
        self.hide_to_tray()

    def hide_to_tray(self) -> None:
        self.completer.hide()
        if self.voice.recording:  # o microfone não fica ligado com a janela escondida
            self.voice.cancel()
            self._reset_mic()
        self.hide()
        self.hidden_to_tray.emit()

    def _move_near_tray(self) -> None:
        """Posiciona no canto inferior direito da tela (perto do relógio no Windows)."""
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        margin = 12
        self.move(
            area.right() - self.width() - margin,
            area.bottom() - self.height() - margin - 30,  # 30 ≈ barra de título
        )

    # ------------------------------ eventos ------------------------------ #
    # ------------------------------ ditado ------------------------------ #
    def _dictation_settings(self):
        return getattr(self._agent_ref, "settings", None)

    def dictation_mode(self) -> tuple[str, str]:
        settings = self._dictation_settings()
        if settings is None:
            return "", "O ditado por voz não está disponível nesta configuração."
        return dictation.mode(settings, self._online)

    def toggle_dictation(self) -> None:
        if self._dictation_job is not None:
            return  # ainda transcrevendo o áudio anterior
        if self.voice.recording:
            self.voice.stop()
            self.mic_btn.setText("⏳")
            self.mic_btn.setEnabled(False)
            self.mic_btn.setToolTip("Transcrevendo o áudio…")
            return
        chosen, why = self.dictation_mode()
        if not chosen:
            self.add_message(f"🎤 {why}", "bot")
            return
        if self.voice.start():
            self.mic_btn.setText("⏹")
            self.mic_btn.setToolTip(f"Gravando. Clique para parar e transcrever. {why}")

    def _reset_mic(self) -> None:
        self.mic_btn.setText("🎤")
        self.mic_btn.setEnabled(True)
        self.mic_btn.setToolTip("Ditar por voz (clique de novo para parar e transcrever). "
                                + self.dictation_mode()[1])

    @pyqtSlot(str)
    def _on_voice_recorded(self, path: str) -> None:
        settings = self._dictation_settings()
        job = DictationJob(path, settings, self._online, self)
        job.done.connect(self._on_dictation_done)
        job.finished.connect(job.deleteLater)
        self._dictation_job = job
        job.start()

    @pyqtSlot(str, str)
    def _on_dictation_done(self, text: str, error: str) -> None:
        self._dictation_job = None
        self._reset_mic()
        if error:
            self.add_message(f"🎤 {error}", "bot")
            return
        current = self.input.toPlainText()
        cursor = self.input.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.input.setTextCursor(cursor)
        self.input.insertPlainText((" " if current and not current.endswith((" ", "\n")) else "") + text)
        self.input.setFocus()  # o analista confere e envia; nada sai sozinho

    @pyqtSlot(str)
    def _on_voice_failed(self, message: str) -> None:
        self._reset_mic()
        self.add_message(f"🎤 {message}", "bot")

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        # "X" não encerra o app: apenas volta para a bandeja
        event.ignore()
        self.hide_to_tray()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        width = self.scroll.viewport().width()
        for bubble in self._bubbles:
            bubble.update_max_width(width)
        if self.new_messages_btn.isVisible():
            self._place_new_messages_button()

    def shutdown(self) -> None:
        """Encerra a thread do worker (chamado apenas no 'Sair' real)."""
        self.recorder.stop_and_wait()  # não deixa o vídeo pela metade
        self.voice.cancel()
        if self._dictation_job is not None:
            self._dictation_job.wait(3000)
        self._worker.cancel_pending()
        self._worker.cancel_current()
        self._thread.quit()
        if not self._thread.wait(3000):
            log.warning("Worker do agente não finalizou a tempo; encerrando mesmo assim.")
