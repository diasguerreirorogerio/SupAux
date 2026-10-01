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

# Paletas: os nomes em maiúsculas abaixo continuam valendo como cores de status
# (sucesso/aviso/erro), que funcionam bem nos dois temas.
DARK = {
    "BG": "#1e1f24", "SURFACE": "#26282e", "SURFACE_ALT": "#2f323a", "BORDER": "#3a3d46",
    "TEXT": "#e8e9ed", "TEXT_MUTED": "#9a9ca5", "ACCENT": "#4f8cff", "ACCENT_HOVER": "#6a9fff",
    "USER_BUBBLE": "#3867d6", "BOT_BUBBLE": "#2f323a", "ERROR": "#ff6b6b",
    "ERROR_BG": "#3a2327", "ERROR_BORDER": "#5a2e33", "LINK": "#8ab4ff", "LINK_VISITED": "#b39dff",
}
LIGHT = {
    "BG": "#f7f8fa", "SURFACE": "#ffffff", "SURFACE_ALT": "#eef0f4", "BORDER": "#d5d8df",
    "TEXT": "#1f2328", "TEXT_MUTED": "#6b7280", "ACCENT": "#2f6fdf", "ACCENT_HOVER": "#4a84e8",
    "USER_BUBBLE": "#2f6fdf", "BOT_BUBBLE": "#e9ecf2", "ERROR": "#b42318",
    "ERROR_BG": "#fdecec", "ERROR_BORDER": "#f5c2c0", "LINK": "#1a56db", "LINK_VISITED": "#6d3fc4",
}
THEMES = {"escuro": DARK, "claro": LIGHT}
AUTO = "automatico"  # segue o claro/escuro do sistema operacional


def resolve_theme(name: str) -> str:
    """'automatico' vira 'escuro' ou 'claro' conforme o Windows (escuro se desconhecido)."""
    if name != AUTO:
        return name if name in THEMES else "escuro"
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QGuiApplication

    app = QGuiApplication.instance()
    scheme = app.styleHints().colorScheme() if app is not None else Qt.ColorScheme.Unknown
    return "claro" if scheme == Qt.ColorScheme.Light else "escuro"
DEFAULT_FONT_PT = 10
MIN_FONT_PT, MAX_FONT_PT = 8, 18

BG = DARK["BG"]
SURFACE = DARK["SURFACE"]
SURFACE_ALT = DARK["SURFACE_ALT"]
BORDER = DARK["BORDER"]
TEXT = DARK["TEXT"]
TEXT_MUTED = DARK["TEXT_MUTED"]
ACCENT = DARK["ACCENT"]
ACCENT_HOVER = DARK["ACCENT_HOVER"]
USER_BUBBLE = DARK["USER_BUBBLE"]
BOT_BUBBLE = DARK["BOT_BUBBLE"]
ERROR = "#e5484d"
SUCCESS = "#2fb67c"
WARNING = "#e29512"


def build_stylesheet(p: dict, font_pt: float = DEFAULT_FONT_PT) -> str:
    return f"""
QWidget {{
    background-color: {p['BG']};
    color: {p['TEXT']};
    font-family: "Segoe UI", "Inter", "Helvetica Neue", Arial, sans-serif;
    font-size: {font_pt:g}pt;
}}
QToolTip {{
    background-color: {p['SURFACE_ALT']};
    color: {p['TEXT']};
    border: 1px solid {p['BORDER']};
    padding: 4px;
}}

/* ---------- Cabeçalho ---------- */
#Header {{
    background-color: {p['SURFACE']};
    border-bottom: 1px solid {p['BORDER']};
}}
#HeaderTitle {{ font-size: 12pt; font-weight: 600; background: transparent; }}
#HeaderSubtitle {{ color: {p['TEXT_MUTED']}; font-size: 8.5pt; background: transparent; }}

/* ---------- Área de mensagens ---------- */
QScrollArea, #MessagesContainer {{ border: none; background-color: {p['BG']}; }}
QScrollBar:vertical {{
    background: transparent; width: 8px; margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {p['BORDER']}; border-radius: 4px; min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{ background: {p['TEXT_MUTED']}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ height: 0; background: none; }}

#UserBubble {{
    background-color: {p['USER_BUBBLE']};
    color: white;
    border-radius: 14px;
    border-bottom-right-radius: 4px;
    padding: 9px 13px;
}}
#BotBubble {{
    background-color: {p['BOT_BUBBLE']};
    color: {p['TEXT']};
    border-radius: 14px;
    border-bottom-left-radius: 4px;
    padding: 9px 13px;
}}
#ErrorBubble {{
    background-color: {p['ERROR_BG']};
    color: {p['ERROR']};
    border: 1px solid {p['ERROR_BORDER']};
    border-radius: 10px;
    padding: 8px 12px;
}}
#UserBubble[found="true"], #BotBubble[found="true"], #ErrorBubble[found="true"] {{
    border: 2px solid {p['ACCENT']};
}}
#FindBar {{ background-color: {p['BOT_BUBBLE']}; padding: 2px 8px; }}
#Timestamp {{ color: {p['TEXT_MUTED']}; font-size: 7.5pt; background: transparent; }}
#TypingLabel {{ color: {p['TEXT_MUTED']}; font-style: italic; background: transparent; padding-left: 16px; }}

/* ---------- Área de entrada ---------- */
#InputBar {{
    background-color: {p['SURFACE']};
    border-top: 1px solid {p['BORDER']};
}}
#QuickAction {{
    background: transparent;
    color: {p['ACCENT']};
    border: 1px solid {p['ACCENT']};
    border-radius: 9px;
    padding: 1px 8px;
    font-size: 8pt;
}}
#QuickAction:hover {{ background-color: {p['ACCENT']}; color: white; }}
#NewMessagesButton {{
    background-color: {p['ACCENT']};
    color: white;
    border: none;
    border-radius: 12px;
    padding: 4px 12px;
}}
#CompletionPopup {{
    background-color: {p['BOT_BUBBLE']};
    color: {p['TEXT']};
    border: 1px solid {p['ACCENT']};
    border-radius: 8px;
    padding: 2px;
}}
#CompletionPopup::item {{ padding: 3px 6px; }}
#CompletionPopup::item:selected {{ background-color: {p['ACCENT']}; color: white; }}
#MessageInput {{
    background-color: {p['SURFACE_ALT']};
    border: 1px solid {p['BORDER']};
    border-radius: 10px;
    padding: 6px 8px;
    selection-background-color: {p['ACCENT']};
}}
#MessageInput:focus {{ border: 1px solid {p['ACCENT']}; }}

QPushButton {{
    background-color: {p['SURFACE_ALT']};
    border: 1px solid {p['BORDER']};
    border-radius: 8px;
    padding: 6px 14px;
}}
QPushButton:hover {{ background-color: {p['BORDER']}; }}
QPushButton:disabled {{ color: {p['TEXT_MUTED']}; }}
#SendButton {{
    background-color: {p['ACCENT']};
    border: none;
    color: white;
    font-weight: 600;
    border-radius: 10px;
    min-width: 40px; min-height: 36px;
}}
#SendButton:hover {{ background-color: {p['ACCENT_HOVER']}; }}
#SendButton:disabled {{ background-color: {p['BORDER']}; color: {p['TEXT_MUTED']}; }}
#IconButton {{
    background: transparent; border: none; padding: 4px 8px; color: {p['TEXT_MUTED']};
}}
#IconButton:hover {{ color: {p['TEXT']}; background-color: {p['SURFACE_ALT']}; }}
#RateButton {{
    background: transparent; border: none; padding: 0 3px; font-size: 8pt;
    min-width: 0; min-height: 0;
}}
#RateButton:hover {{ background-color: {p['SURFACE_ALT']}; border-radius: 4px; }}

/* ---------- Diálogos / formulários ---------- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background-color: {p['SURFACE_ALT']};
    border: 1px solid {p['BORDER']};
    border-radius: 6px;
    padding: 5px 7px;
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border: 1px solid {p['ACCENT']}; }}
QTabWidget::pane {{ border: 1px solid {p['BORDER']}; border-radius: 6px; top: -1px; }}
QTabBar::tab {{
    background: {p['SURFACE']}; color: {p['TEXT_MUTED']};
    padding: 7px 14px; border: 1px solid {p['BORDER']}; border-bottom: none;
    border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px;
}}
QTabBar::tab:selected {{ background: {p['SURFACE_ALT']}; color: {p['TEXT']}; }}
QCheckBox {{ background: transparent; }}
#HintLabel {{ color: {p['TEXT_MUTED']}; font-size: 8.5pt; }}

QMenu {{
    background-color: {p['SURFACE']};
    border: 1px solid {p['BORDER']};
    padding: 4px;
}}
QMenu::item {{ padding: 6px 22px; border-radius: 4px; }}
QMenu::item:selected {{ background-color: {p['ACCENT']}; color: white; }}
QMenu::separator {{ height: 1px; background: {p['BORDER']}; margin: 4px 8px; }}
"""


STYLESHEET = build_stylesheet(DARK)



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


def apply_theme(app, name: str = "escuro", font_pt: float = DEFAULT_FONT_PT) -> None:
    """Folha de estilos + cores que o QSS não alcança (links em textos Markdown).

    Pode ser chamada de novo a qualquer momento (troca de tema ou zoom).
    """
    p = THEMES[resolve_theme(name)]
    font_pt = max(MIN_FONT_PT, min(MAX_FONT_PT, font_pt))
    app.setStyleSheet(build_stylesheet(p, font_pt))
    palette = app.palette()
    palette.setColor(QPalette.ColorRole.Link, QColor(p["LINK"]))
    palette.setColor(QPalette.ColorRole.LinkVisited, QColor(p["LINK_VISITED"]))
    app.setPalette(palette)
