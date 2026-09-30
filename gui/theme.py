"""Tema visual (paleta, folha de estilos QSS) e ícone gerado em tempo de execução."""
from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QIcon,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
)

# Paleta escura inspirada em apps de chat modernos
BG = "#1e1f24"
SURFACE = "#26282e"
SURFACE_ALT = "#2f323a"
BORDER = "#3a3d46"
TEXT = "#e8e9ed"
TEXT_MUTED = "#9a9ca5"
ACCENT = "#4f8cff"
ACCENT_HOVER = "#6a9fff"
USER_BUBBLE = "#3867d6"
BOT_BUBBLE = "#2f323a"
ERROR = "#ff6b6b"
SUCCESS = "#3ecf8e"
WARNING = "#f5a524"

STYLESHEET = f"""
QWidget {{
    background-color: {BG};
    color: {TEXT};
    font-family: "Segoe UI", "Inter", "Helvetica Neue", Arial, sans-serif;
    font-size: 10pt;
}}
QToolTip {{
    background-color: {SURFACE_ALT};
    color: {TEXT};
    border: 1px solid {BORDER};
    padding: 4px;
}}

/* ---------- Cabeçalho ---------- */
#Header {{
    background-color: {SURFACE};
    border-bottom: 1px solid {BORDER};
}}
#HeaderTitle {{ font-size: 12pt; font-weight: 600; background: transparent; }}
#HeaderSubtitle {{ color: {TEXT_MUTED}; font-size: 8.5pt; background: transparent; }}

/* ---------- Área de mensagens ---------- */
QScrollArea, #MessagesContainer {{ border: none; background-color: {BG}; }}
QScrollBar:vertical {{
    background: transparent; width: 8px; margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {BORDER}; border-radius: 4px; min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{ background: {TEXT_MUTED}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ height: 0; background: none; }}

#UserBubble {{
    background-color: {USER_BUBBLE};
    color: white;
    border-radius: 14px;
    border-bottom-right-radius: 4px;
    padding: 9px 13px;
}}
#BotBubble {{
    background-color: {BOT_BUBBLE};
    color: {TEXT};
    border-radius: 14px;
    border-bottom-left-radius: 4px;
    padding: 9px 13px;
}}
#ErrorBubble {{
    background-color: #3a2327;
    color: {ERROR};
    border: 1px solid #5a2e33;
    border-radius: 10px;
    padding: 8px 12px;
}}
#Timestamp {{ color: {TEXT_MUTED}; font-size: 7.5pt; background: transparent; }}
#TypingLabel {{ color: {TEXT_MUTED}; font-style: italic; background: transparent; padding-left: 16px; }}

/* ---------- Área de entrada ---------- */
#InputBar {{
    background-color: {SURFACE};
    border-top: 1px solid {BORDER};
}}
#MessageInput {{
    background-color: {SURFACE_ALT};
    border: 1px solid {BORDER};
    border-radius: 10px;
    padding: 6px 8px;
    selection-background-color: {ACCENT};
}}
#MessageInput:focus {{ border: 1px solid {ACCENT}; }}

QPushButton {{
    background-color: {SURFACE_ALT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 6px 14px;
}}
QPushButton:hover {{ background-color: {BORDER}; }}
QPushButton:disabled {{ color: {TEXT_MUTED}; }}
#SendButton {{
    background-color: {ACCENT};
    border: none;
    color: white;
    font-weight: 600;
    border-radius: 10px;
    min-width: 40px; min-height: 36px;
}}
#SendButton:hover {{ background-color: {ACCENT_HOVER}; }}
#SendButton:disabled {{ background-color: {BORDER}; color: {TEXT_MUTED}; }}
#IconButton {{
    background: transparent; border: none; padding: 4px 8px; color: {TEXT_MUTED};
}}
#IconButton:hover {{ color: {TEXT}; background-color: {SURFACE_ALT}; }}
#RateButton {{
    background: transparent; border: none; padding: 0 3px; font-size: 8pt;
    min-width: 0; min-height: 0;
}}
#RateButton:hover {{ background-color: {SURFACE_ALT}; border-radius: 4px; }}

/* ---------- Diálogos / formulários ---------- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background-color: {SURFACE_ALT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 5px 7px;
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border: 1px solid {ACCENT}; }}
QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 6px; top: -1px; }}
QTabBar::tab {{
    background: {SURFACE}; color: {TEXT_MUTED};
    padding: 7px 14px; border: 1px solid {BORDER}; border-bottom: none;
    border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px;
}}
QTabBar::tab:selected {{ background: {SURFACE_ALT}; color: {TEXT}; }}
QCheckBox {{ background: transparent; }}
#HintLabel {{ color: {TEXT_MUTED}; font-size: 8.5pt; }}

QMenu {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    padding: 4px;
}}
QMenu::item {{ padding: 6px 22px; border-radius: 4px; }}
QMenu::item:selected {{ background-color: {ACCENT}; color: white; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 8px; }}
"""


def create_app_icon(status_color: str | None = None) -> QIcon:
    """Desenha o ícone (balão de chat) via QPainter — dispensa arquivos binários.

    `status_color` adiciona um pequeno indicador de status no canto.
    """
    icon = QIcon()
    for size in (16, 20, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(_draw_icon(size, status_color))
    return icon


def _draw_icon(size: int, status_color: str | None) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    s = float(size)
    # Balão arredondado
    body = QRectF(s * 0.06, s * 0.08, s * 0.88, s * 0.68)
    path = QPainterPath()
    path.addRoundedRect(body, s * 0.2, s * 0.2)
    # "Rabinho" do balão
    tail = QPainterPath()
    tail.moveTo(s * 0.26, s * 0.70)
    tail.lineTo(s * 0.20, s * 0.94)
    tail.lineTo(s * 0.48, s * 0.72)
    tail.closeSubpath()
    path = path.united(tail)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(ACCENT)))
    p.drawPath(path)

    # Três pontinhos (conversa)
    p.setBrush(QBrush(QColor("white")))
    r = s * 0.075
    cy = body.center().y()
    for cx in (s * 0.30, s * 0.50, s * 0.70):
        p.drawEllipse(QRectF(cx - r, cy - r, 2 * r, 2 * r))

    if status_color:
        d = s * 0.34
        p.setPen(QPen(QColor(BG), max(1.0, s * 0.05)))
        p.setBrush(QBrush(QColor(status_color)))
        p.drawEllipse(QRectF(s - d - 1, s - d - 1, d, d))

    p.end()
    return pm


def app_font() -> QFont:
    f = QFont("Segoe UI")
    f.setPointSizeF(10)
    return f


def apply_theme(app) -> None:
    """Folha de estilos + cores que o QSS não alcança (links em textos Markdown)."""
    app.setStyleSheet(STYLESHEET)
    palette = app.palette()
    palette.setColor(QPalette.ColorRole.Link, QColor("#8ab4ff"))
    palette.setColor(QPalette.ColorRole.LinkVisited, QColor("#b39dff"))
    app.setPalette(palette)
