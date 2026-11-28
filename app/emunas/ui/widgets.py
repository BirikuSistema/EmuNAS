"""Reusable Obsidian widgets: StatusPill, FeatureChip, ActionCard, ModernProgressModal, ShareSyncOptionsWidget, AsyncWorker."""
from typing import Callable, Optional

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    Signal = QtCore.Signal
except ImportError:  # pragma: no cover
    from PyQt6 import QtCore, QtGui, QtWidgets
    Signal = QtCore.pyqtSignal

from ..i18n import tr


def make_pointing_cursor(widget: "QtWidgets.QWidget") -> None:
    widget.setCursor(QtGui.QCursor(QtCore.Qt.CursorShape.PointingHandCursor))


class StatusPill(QtWidgets.QLabel):
    """Colored pill badge for live connectivity or status."""

    PALETTES = {
        "green": ("#4ade80", "rgba(34, 197, 94, 0.14)", "rgba(34, 197, 94, 0.35)"),
        "red": ("#f87171", "rgba(239, 68, 68, 0.14)", "rgba(239, 68, 68, 0.35)"),
        "amber": ("#fbbf24", "rgba(245, 158, 11, 0.14)", "rgba(245, 158, 11, 0.35)"),
        "blue": ("#60a5fa", "rgba(59, 130, 246, 0.14)", "rgba(59, 130, 246, 0.35)"),
        "purple": ("#c084fc", "rgba(168, 85, 247, 0.14)", "rgba(168, 85, 247, 0.35)"),
        "muted": ("#94a3b8", "rgba(148, 163, 184, 0.10)", "rgba(148, 163, 184, 0.22)"),
    }

    def __init__(self, text: str = "", tone: str = "muted", parent=None):
        super().__init__(text, parent)
        self.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.set_tone(tone, text)

    def set_tone(self, tone: str, text: Optional[str] = None) -> None:
        if text is not None:
            self.setText(text)
        fg, bg, bd = self.PALETTES.get(tone, self.PALETTES["muted"])
        self.setStyleSheet(
            f"QLabel {{ color: {fg}; background-color: {bg}; border: 1px solid {bd}; "
            "border-radius: 10px; padding: 3px 9px; font-size: 11px; font-weight: 600; }}"
        )


class FeatureChip(QtWidgets.QLabel):
    """Compact feature or console badge."""

    def __init__(self, text: str, tone: str = "blue", parent=None):
        super().__init__(text, parent)
        self.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        fg, bg, bd = StatusPill.PALETTES.get(tone, StatusPill.PALETTES["blue"])
        self.setStyleSheet(
            f"QLabel {{ color: {fg}; background-color: {bg}; border: 1px solid {bd}; "
            "border-radius: 6px; padding: 2px 7px; font-size: 10px; font-weight: 700; }}"
        )


class ActionCard(QtWidgets.QFrame):
    """Obsidian rounded card container."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("actionCard")


class ModernProgressModal(QtWidgets.QDialog):
    """Sleek indeterminate progress modal."""

    def __init__(self, title: str, message: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(400)
        self.setWindowFlags(self.windowFlags() & ~QtCore.Qt.WindowType.WindowCloseButtonHint)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 22)
        lay.setSpacing(14)

        self.title_lbl = QtWidgets.QLabel(title)
        self.title_lbl.setStyleSheet("font-size: 15px; font-weight: 700; color: #f1f5f9;")
        lay.addWidget(self.title_lbl)

        self.msg_lbl = QtWidgets.QLabel(message or "...")
        self.msg_lbl.setWordWrap(True)
        self.msg_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        lay.addWidget(self.msg_lbl)

        self.bar = QtWidgets.QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setStyleSheet(
            "QProgressBar { background-color: #0b101b; border: none; border-radius: 3px; }"
            "QProgressBar::chunk { background-color: #3b82f6; border-radius: 3px; }"
        )
        lay.addWidget(self.bar)

    def set_message(self, text: str) -> None:
        self.msg_lbl.setText(text)


class AsyncWorker(QtCore.QThread):
    """Runs a callable off the UI thread and emits finished_ok / failed / log_line."""

    finished_ok = Signal(object)
    failed = Signal(str)
    log_line = Signal(str)

    def __init__(self, fn: Callable, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self) -> None:
        try:
            res = self.fn(lambda m: self.log_line.emit(str(m)))
            self.finished_ok.emit(res)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


class ShareSyncOptionsWidget(QtWidgets.QWidget):
    """Single-Emulation RW sync options used by SetupWizard and EditShareDialog."""

    def __init__(self, lang: str = "es", share: Optional[dict] = None, parent=None):
        super().__init__(parent)
        self.lang = lang
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(8)

        self.chk_saves = QtWidgets.QCheckBox(tr(lang, "opt_sync_saves"))
        self.chk_bios = QtWidgets.QCheckBox(tr(lang, "opt_sync_bios"))
        self.chk_media = QtWidgets.QCheckBox(tr(lang, "opt_sync_media"))

        for cb in (self.chk_saves, self.chk_bios, self.chk_media):
            make_pointing_cursor(cb)
            lay.addWidget(cb)

        if share:
            self.load_from_share(share)
        else:
            self.chk_saves.setChecked(True)
            self.chk_bios.setChecked(True)
            self.chk_media.setChecked(True)

    def load_from_share(self, s: dict) -> None:
        self.chk_saves.setChecked(bool(s.get("sync_saves", False)))
        self.chk_bios.setChecked(bool(s.get("sync_bios", False)))
        self.chk_media.setChecked(bool(s.get("sync_media", False)))

    def apply_to_share(self, s: dict) -> None:
        s["sync_saves"] = self.chk_saves.isChecked()
        s["sync_bios"] = self.chk_bios.isChecked()
        s["sync_media"] = self.chk_media.isChecked()
        s["dolphin_bookmark"] = True
