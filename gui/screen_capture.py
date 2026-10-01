"""Captura de uma área da tela para anexar ao chat (📷).

Tira uma foto da tela onde está o mouse, mostra por cima de tudo com um véu
escuro e deixa o analista arrastar um retângulo. Soltar o mouse entrega a
imagem recortada; Esc (ou clique sem arrastar) cancela.
"""
from __future__ import annotations

from PyQt6.QtCore import QPoint, QRect, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QGuiApplication, QImage, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QWidget

MIN_SIZE = 8  # px: menor que isso é tratado como clique (cancela)


def grab_screen_under_cursor() -> tuple[QPixmap, QRect] | None:
    screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
    if screen is None:
        return None
    pixmap = screen.grabWindow(0)
    if pixmap.isNull():
        return None
    return pixmap, screen.geometry()


class RegionSelector(QWidget):
    captured = pyqtSignal(object)  # QImage recortada
    cancelled = pyqtSignal()

    def __init__(self, pixmap: QPixmap, geometry: QRect) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setWindowTitle("Selecione a área — Esc cancela")
        self._pixmap = pixmap
        self._origin: QPoint | None = None
        self._current: QPoint | None = None
        self.setGeometry(geometry)

    def selection(self) -> QRect:
        if self._origin is None or self._current is None:
            return QRect()
        return QRect(self._origin, self._current).normalized()

    def crop(self, rect: QRect) -> QImage:
        """Recorte em pixels reais (telas com escala 125%/150% têm mais pixels que pontos)."""
        ratio = self._pixmap.devicePixelRatio() or 1.0
        if ratio == 1.0 and self.width():
            ratio = self._pixmap.width() / self.width()
        real = QRect(int(rect.x() * ratio), int(rect.y() * ratio),
                     int(rect.width() * ratio), int(rect.height() * ratio))
        return self._pixmap.copy(real).toImage()

    # ------------------------------ eventos ------------------------------ #
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.drawPixmap(self.rect(), self._pixmap)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 110))  # véu escuro
        rect = self.selection()
        if not rect.isNull():
            source = self.crop(rect)
            painter.drawImage(rect, source)  # área escolhida aparece sem o véu
            painter.setPen(QPen(QColor("#4f8cff"), 2))
            painter.drawRect(rect)
        else:
            painter.setPen(QColor("white"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                             "Arraste para selecionar a área do erro · Esc cancela")
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._origin = self._current = event.position().toPoint()
            self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._origin is not None:
            self._current = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton or self._origin is None:
            return
        self._current = event.position().toPoint()
        self.finish()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
            self.close()

    def finish(self) -> None:
        rect = self.selection()
        if rect.width() < MIN_SIZE or rect.height() < MIN_SIZE:
            self.cancelled.emit()
        else:
            self.captured.emit(self.crop(rect))
        self.close()
