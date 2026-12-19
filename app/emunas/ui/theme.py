"""Obsidian / SteamOS dark theme tokens, unified QSS, and QPainter vector icons."""
try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    try:
        from PyQt6 import QtCore, QtGui, QtWidgets
    except ImportError:
        QtCore = QtGui = QtWidgets = None

from .. import APP_ID
from ..system import HOME

COLORS = {
    "bg_root": "#090d16",
    "bg_sidebar": "#0d1320",
    "bg_card": "#121a2b",
    "bg_card_alt": "#162036",
    "bg_input": "#0b101b",
    "border": "#1e2b42",
    "border_hover": "#2d4063",
    "accent": "#3b82f6",
    "accent_hover": "#60a5fa",
    "accent_dim": "rgba(59, 130, 246, 0.16)",
    "text_primary": "#f1f5f9",
    "text_secondary": "#94a3b8",
    "text_muted": "#64748b",
    "green": "#22c55e",
    "red": "#ef4444",
    "amber": "#f59e0b",
    "purple": "#a855f7",
}

UNIFIED_QSS = """
QMainWindow, QDialog, QWidget#rootWidget {
    background-color: #090d16;
    color: #f1f5f9;
    font-family: "Inter", "Noto Sans", "Segoe UI", sans-serif;
    font-size: 13px;
}

QWidget#sidebar {
    background-color: #0d1320;
    border-right: 1px solid #1b2538;
}

QFrame#sidebarStatusCard {
    background-color: #121a2b;
    border: 1px solid #1e2b42;
    border-radius: 10px;
}

QLabel#brandTitle {
    color: #f1f5f9;
    font-size: 17px;
    font-weight: 700;
}

QLabel#brandVersion {
    color: #60a5fa;
    background-color: rgba(59, 130, 246, 0.14);
    border: 1px solid rgba(59, 130, 246, 0.35);
    border-radius: 6px;
    padding: 1px 6px;
    font-size: 10px;
    font-weight: 700;
}

QLabel#viewTitle {
    color: #f1f5f9;
    font-size: 20px;
    font-weight: 700;
}

QLabel#mutedLabel {
    color: #94a3b8;
    font-size: 12px;
}

QPushButton#navBtn {
    text-align: left;
    padding: 10px 12px;
    border: none;
    border-left: 3px solid transparent;
    border-radius: 8px;
    background-color: transparent;
    color: #94a3b8;
    font-size: 13px;
    font-weight: 500;
}

QPushButton#navBtn:hover {
    background-color: #121a2b;
    color: #f1f5f9;
}

QPushButton#navBtn[active="true"] {
    background-color: rgba(59, 130, 246, 0.16);
    border-left: 3px solid #3b82f6;
    color: #f1f5f9;
    font-weight: 600;
}

QFrame#actionCard {
    background-color: #121a2b;
    border: 1px solid #1e2b42;
    border-radius: 12px;
}

QFrame#actionCard:hover {
    border-color: #2d4063;
}

QFrame#bannerCard {
    background-color: rgba(59, 130, 246, 0.12);
    border: 1px solid #3b82f6;
    border-radius: 10px;
}

QPushButton {
    background-color: #162036;
    color: #f1f5f9;
    border: 1px solid #24324d;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 500;
    min-height: 20px;
}

QPushButton:hover {
    background-color: #1e2c48;
    border-color: #3b82f6;
}

QPushButton:pressed {
    background-color: #121a2b;
}

QPushButton:disabled {
    color: #64748b;
    background-color: #0d1320;
    border-color: #1b2538;
}

QPushButton#primaryBtn {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #3b82f6, stop:1 #2563eb);
    color: #ffffff;
    border: 1px solid #3b82f6;
    font-weight: 600;
}

QPushButton#primaryBtn:hover {
    background-color: #2563eb;
    border-color: #60a5fa;
}

QPushButton#dangerBtn {
    background-color: rgba(239, 68, 68, 0.12);
    color: #fca5a5;
    border: 1px solid rgba(239, 68, 68, 0.38);
}

QPushButton#dangerBtn:hover {
    background-color: rgba(239, 68, 68, 0.25);
    border-color: #ef4444;
}

QPushButton#segmentedBtn {
    background-color: #0b101b;
    color: #94a3b8;
    border: 1px solid #1e2b42;
    border-radius: 7px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 600;
}

QPushButton#segmentedBtn[active="true"] {
    background-color: rgba(59, 130, 246, 0.18);
    color: #60a5fa;
    border-color: #3b82f6;
}

QPushButton#linkBtn {
    background-color: transparent;
    color: #60a5fa;
    border: none;
    padding: 2px 4px;
    font-size: 12px;
    font-weight: 600;
    text-align: left;
}

QPushButton#linkBtn:hover {
    color: #93c5fd;
    background-color: transparent;
    border: none;
}

QPushButton#tableBtn {
    background-color: #162036;
    color: #f1f5f9;
    border: 1px solid #24324d;
    border-radius: 6px;
    padding: 4px 10px;
    font-size: 12px;
    min-height: 22px;
}

QPushButton#tableBtn:hover {
    background-color: #1e2c48;
    border-color: #3b82f6;
}

QPushButton#tableDangerBtn {
    background-color: rgba(239, 68, 68, 0.14);
    color: #fca5a5;
    border: 1px solid rgba(239, 68, 68, 0.4);
    border-radius: 6px;
    padding: 4px 10px;
    font-size: 12px;
    min-height: 22px;
}

QPushButton#tableDangerBtn:hover {
    background-color: rgba(239, 68, 68, 0.25);
    border-color: #ef4444;
}

QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTextEdit {
    background-color: #0b101b;
    color: #f1f5f9;
    border: 1px solid #24324d;
    border-radius: 7px;
    padding: 6px 10px;
    selection-background-color: #3b82f6;
}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {
    border-color: #3b82f6;
}

QComboBox {
    padding-right: 28px;
}

QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    border: none;
    border-left: 1px solid #1e2b42;
    width: 24px;
}

QComboBox::down-arrow {
    image: none;
    width: 0px;
    height: 0px;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 6px solid #94a3b8;
}

QComboBox::down-arrow:disabled {
    border-top-color: #475569;
}

QComboBox QAbstractItemView {
    background-color: #121a2b;
    color: #f1f5f9;
    border: 1px solid #24324d;
    selection-background-color: #3b82f6;
}

QSpinBox {
    padding-right: 18px;
    font-weight: 600;
}

QCheckBox {
    spacing: 8px;
    color: #e2e8f0;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #334155;
    background-color: #0b101b;
}

QCheckBox::indicator:checked {
    background-color: #3b82f6;
    border-color: #3b82f6;
}

QTableWidget, QListWidget {
    background-color: #121a2b;
    alternate-background-color: #162036;
    color: #f1f5f9;
    border: 1px solid #1e2b42;
    border-radius: 10px;
    gridline-color: #1b2538;
}

QHeaderView::section {
    background-color: #0d1320;
    color: #94a3b8;
    border: none;
    border-bottom: 1px solid #1e2b42;
    padding: 8px 10px;
    font-weight: 600;
}

QScrollArea {
    border: none;
    background-color: transparent;
}

QScrollBar:vertical {
    background: #090d16;
    width: 8px;
    border-radius: 4px;
}

QScrollBar::handle:vertical {
    background: #24324d;
    border-radius: 4px;
    min-height: 24px;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""


def render_nav_icon(kind: str, active: bool = False) -> "QtGui.QIcon":
    """Renders crisp HiDPI QPainter vector icons for the 4 sidebar views."""
    sz = 36
    pm = QtGui.QPixmap(sz, sz)
    pm.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    color = QtGui.QColor("#60a5fa" if active else "#94a3b8")
    pen = QtGui.QPen(color, 2.5, QtCore.Qt.PenStyle.SolidLine, QtCore.Qt.PenCapStyle.RoundCap, QtCore.Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)

    if kind == "nas":
        p.drawRoundedRect(QtCore.QRectF(6, 7, 24, 9), 2.5, 2.5)
        p.drawRoundedRect(QtCore.QRectF(6, 20, 24, 9), 2.5, 2.5)
        p.setBrush(color)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.drawEllipse(QtCore.QPointF(11.5, 11.5), 1.8, 1.8)
        p.drawEllipse(QtCore.QPointF(11.5, 24.5), 1.8, 1.8)
    elif kind == "emulators":
        p.drawRoundedRect(QtCore.QRectF(5, 10, 26, 16), 7, 7)
        p.drawLine(QtCore.QPointF(10, 18), QtCore.QPointF(15, 18))
        p.drawLine(QtCore.QPointF(12.5, 15.5), QtCore.QPointF(12.5, 20.5))
        p.setBrush(color)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.drawEllipse(QtCore.QPointF(23.5, 16), 1.7, 1.7)
        p.drawEllipse(QtCore.QPointF(20.5, 19.5), 1.7, 1.7)
    elif kind == "steam":
        p.drawRoundedRect(QtCore.QRectF(6, 6, 10, 10), 2.5, 2.5)
        p.drawRoundedRect(QtCore.QRectF(20, 6, 10, 10), 2.5, 2.5)
        p.drawRoundedRect(QtCore.QRectF(6, 20, 10, 10), 2.5, 2.5)
        p.drawRoundedRect(QtCore.QRectF(20, 20, 10, 10), 2.5, 2.5)
    else:  # saves
        p.drawArc(QtCore.QRectF(7, 7, 22, 22), 30 * 16, 130 * 16)
        p.drawArc(QtCore.QRectF(7, 7, 22, 22), 210 * 16, 130 * 16)
        p.drawLine(QtCore.QPointF(25, 9), QtCore.QPointF(29, 13))
        p.drawLine(QtCore.QPointF(25, 9), QtCore.QPointF(21, 13))
        p.drawLine(QtCore.QPointF(11, 27), QtCore.QPointF(7, 23))
        p.drawLine(QtCore.QPointF(11, 27), QtCore.QPointF(15, 23))

    p.end()
    pm.setDevicePixelRatio(2.0)
    return QtGui.QIcon(pm)


def render_app_pixmap(size: int = 64) -> "QtGui.QPixmap":
    pm = QtGui.QPixmap(size, size)
    pm.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)

    grad = QtGui.QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QtGui.QColor("#3b82f6"))
    grad.setColorAt(1.0, QtGui.QColor("#1d4ed8"))
    p.setBrush(grad)
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    r = size * 0.22
    p.drawRoundedRect(QtCore.QRectF(2, 2, size - 4, size - 4), r, r)

    p.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), max(2.0, size * 0.06)))
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    m = size * 0.26
    w = size - 2 * m
    p.drawRoundedRect(QtCore.QRectF(m, m, w, w * 0.42), 3, 3)
    p.drawRoundedRect(QtCore.QRectF(m, m + w * 0.56, w, w * 0.42), 3, 3)
    p.setBrush(QtGui.QColor("#22c55e"))
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    dot = size * 0.09
    p.drawEllipse(QtCore.QPointF(m + w * 0.2, m + w * 0.21), dot / 2, dot / 2)
    p.drawEllipse(QtCore.QPointF(m + w * 0.2, m + w * 0.77), dot / 2, dot / 2)
    p.end()
    return pm


def create_app_icon() -> "QtGui.QIcon":
    icon = QtGui.QIcon()
    for sz in (32, 64, 128):
        icon.addPixmap(render_app_pixmap(sz))
    return icon


def install_system_icons_and_desktop() -> None:
    try:
        icon_dir = HOME / ".local" / "share" / "icons" / "hicolor" / "128x128" / "apps"
        icon_dir.mkdir(parents=True, exist_ok=True)
        render_app_pixmap(128).save(str(icon_dir / f"{APP_ID}.png"), "PNG")
        target_dir = HOME / ".local" / "share" / "nas-roms"
        if target_dir.is_dir():
            render_app_pixmap(128).save(str(target_dir / f"{APP_ID}.png"), "PNG")
    except Exception:
        pass
