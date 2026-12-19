"""MainWindow with Obsidian 208px sidebar, vector icons, live NAS card, and 4 views."""
from typing import Callable, Optional

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PyQt6 import QtCore, QtGui, QtWidgets

from .. import APP_TITLE, VERSION
from ..config import PROTO_LABEL, load_cfg, save_cfg
from ..i18n import tr
from ..services.mounts import get_status
from ..services.updater import _check_updates_silent, perform_update
from ..system import Root, detect_hardware_profile, read_logs
from .theme import render_app_pixmap, render_nav_icon
from .view_nas import NasView
from .view_saves import SavesView
from .widgets import AsyncWorker, FeatureChip, ModernProgressModal, make_pointing_cursor

_NAV_DEFS = (
    ("nav_nas", "nas"),
    ("nav_emulators", "emulators"),
    ("nav_steam", "steam"),
    ("nav_saves", "saves"),
)


class LogsDialog(QtWidgets.QDialog):
    """Integrated diagnostics / log viewer dialog."""

    def __init__(self, lang: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr(lang, "btn_logs"))
        self.resize(700, 460)
        lay = QtWidgets.QVBoxLayout(self)
        self.txt = QtWidgets.QPlainTextEdit(read_logs(300))
        self.txt.setReadOnly(True)
        self.txt.setStyleSheet("font-family: monospace; font-size: 12px;")
        lay.addWidget(self.txt, 1)
        btns = QtWidgets.QHBoxLayout()
        btns.addStretch(1)
        btn_close = QtWidgets.QPushButton(tr(lang, "btn_close"))
        make_pointing_cursor(btn_close)
        btn_close.clicked.connect(self.accept)
        btns.addWidget(btn_close)
        lay.addLayout(btns)


class _PlaceholderView(QtWidgets.QWidget):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        lay = QtWidgets.QVBoxLayout(self)
        lbl = QtWidgets.QLabel(title)
        lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet("color: #64748b; font-size: 15px;")
        lay.addWidget(lbl)

    def retranslate(self) -> None:
        pass


class MainWindow(QtWidgets.QMainWindow):
    """Main EmuNAS v5.0 Suite window."""

    def __init__(self, icon: Optional["QtGui.QIcon"] = None, single=None):
        super().__init__()
        self.single = single
        self.cfg = load_cfg()
        self.root = Root()
        self._workers: list[AsyncWorker] = []
        self._update_info: Optional[dict] = None
        self._active_nav_idx = 0
        self._last_nas_state: Optional[bool] = None

        if icon is not None:
            self.setWindowIcon(icon)
        self.setWindowTitle(f"{APP_TITLE} v{VERSION}")
        self.resize(1060, 690)
        self.setMinimumSize(900, 560)

        central = QtWidgets.QWidget()
        central.setObjectName("rootWidget")
        self.setCentralWidget(central)
        root_lay = QtWidgets.QHBoxLayout(central)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        # Sidebar (208px fixed)
        sidebar = QtWidgets.QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(208)
        sb_lay = QtWidgets.QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(14, 18, 14, 14)
        sb_lay.setSpacing(10)

        # Brand header
        brand_row = QtWidgets.QHBoxLayout()
        brand_row.setSpacing(8)
        logo_lbl = QtWidgets.QLabel()
        logo_lbl.setPixmap(render_app_pixmap(28))
        logo_lbl.setFixedSize(28, 28)
        brand = QtWidgets.QLabel(APP_TITLE)
        brand.setObjectName("brandTitle")
        ver_parts = VERSION.split(".")
        ver_display = f"{ver_parts[0]}.{ver_parts[1]}" if len(ver_parts) >= 3 and ver_parts[2] == "0" else VERSION
        ver_lbl = QtWidgets.QLabel(f"v{ver_display}")
        ver_lbl.setObjectName("brandVersion")
        brand_row.addWidget(logo_lbl)
        brand_row.addWidget(brand)
        brand_row.addWidget(ver_lbl)
        brand_row.addStretch(1)
        sb_lay.addLayout(brand_row)

        # Compact live NAS card
        st_card = QtWidgets.QFrame()
        st_card.setObjectName("sidebarStatusCard")
        st_lay = QtWidgets.QVBoxLayout(st_card)
        st_lay.setContentsMargins(10, 8, 10, 8)
        st_lay.setSpacing(4)
        st_top = QtWidgets.QHBoxLayout()
        st_top.setSpacing(6)
        self.nas_dot = QtWidgets.QLabel("●")
        self.nas_dot.setStyleSheet("color: #64748b; font-size: 11px;")
        self.nas_state_lbl = QtWidgets.QLabel(tr(self.lang, "nas_unconfigured"))
        self.nas_state_lbl.setStyleSheet("color: #f1f5f9; font-size: 12px; font-weight: 600;")
        self.nas_proto_chip = FeatureChip("NFS", "blue")
        self.nas_proto_chip.setVisible(False)
        st_top.addWidget(self.nas_dot)
        st_top.addWidget(self.nas_state_lbl, 1)
        st_top.addWidget(self.nas_proto_chip)
        st_lay.addLayout(st_top)

        self.nas_ip_lbl = QtWidgets.QLabel("—")
        self.nas_ip_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")
        st_lay.addWidget(self.nas_ip_lbl)
        sb_lay.addWidget(st_card)
        sb_lay.addSpacing(4)

        # Navigation buttons with QPainter vector icons
        self.nav_buttons: list[QtWidgets.QPushButton] = []
        for idx, (key, kind) in enumerate(_NAV_DEFS):
            btn = QtWidgets.QPushButton("  " + tr(self.lang, key))
            btn.setObjectName("navBtn")
            btn.setIcon(render_nav_icon(kind, active=(idx == 0)))
            btn.setIconSize(QtCore.QSize(18, 18))
            make_pointing_cursor(btn)
            btn.clicked.connect(lambda _=False, i=idx: self.switch_view(i))
            sb_lay.addWidget(btn)
            self.nav_buttons.append(btn)

        sb_lay.addStretch(1)

        # Minimalist footer
        hw = detect_hardware_profile(self.cfg.get("hardware_profile", ""))
        self.hw_lbl = QtWidgets.QLabel(tr(self.lang, "hw_deck" if hw == "steam_deck" else "hw_machine"))
        self.hw_lbl.setObjectName("mutedLabel")
        self.hw_lbl.setWordWrap(True)
        sb_lay.addWidget(self.hw_lbl)

        self.btn_update = QtWidgets.QPushButton()
        self.btn_update.setObjectName("primaryBtn")
        self.btn_update.setVisible(False)
        make_pointing_cursor(self.btn_update)
        self.btn_update.clicked.connect(self._on_update)
        sb_lay.addWidget(self.btn_update)

        foot_row = QtWidgets.QHBoxLayout()
        foot_row.setSpacing(6)
        self.btn_logs = QtWidgets.QPushButton(tr(self.lang, "btn_logs"))
        make_pointing_cursor(self.btn_logs)
        self.btn_logs.clicked.connect(self._show_logs)

        self.btn_es = QtWidgets.QPushButton("ES")
        self.btn_en = QtWidgets.QPushButton("EN")
        for b, code in ((self.btn_es, "es"), (self.btn_en, "en")):
            b.setObjectName("segmentedBtn")
            b.setFixedWidth(36)
            make_pointing_cursor(b)
            b.clicked.connect(lambda _=False, c=code: self._set_lang(c))

        foot_row.addWidget(self.btn_logs, 1)
        foot_row.addWidget(self.btn_es)
        foot_row.addWidget(self.btn_en)
        sb_lay.addLayout(foot_row)
        self._refresh_lang_buttons()

        root_lay.addWidget(sidebar)

        # Stacked 4 views
        self.stack = QtWidgets.QStackedWidget()
        self.view_nas = NasView(
            self.get_cfg,
            self.run_async,
            self.ensure_root,
            self.refresh_status,
            on_navigate=self.switch_view,
        )
        self.view_emulators = self._build_emulators_view()
        self.view_steam = self._build_steam_view()
        self.view_saves = SavesView(self.get_cfg, self.run_async, self.ensure_root)

        for v in (self.view_nas, self.view_emulators, self.view_steam, self.view_saves):
            self.stack.addWidget(v)
        root_lay.addWidget(self.stack, 1)

        self.switch_view(0)
        self._update_sidebar_nas_card(None)
        QtCore.QTimer.singleShot(150, self.refresh_status)
        QtCore.QTimer.singleShot(900, self._check_updates_bg)

    @property
    def lang(self) -> str:
        return self.cfg.get("lang", "es")

    def get_cfg(self) -> dict:
        return self.cfg

    def _build_emulators_view(self) -> QtWidgets.QWidget:
        try:
            from .view_emulators import EmulatorsView
            return EmulatorsView(self.get_cfg, self.run_async)
        except Exception:
            return _PlaceholderView("Emulators")

    def _build_steam_view(self) -> QtWidgets.QWidget:
        try:
            from .view_steam import SteamView
            return SteamView(self.get_cfg, self.run_async)
        except Exception:
            return _PlaceholderView("Steam Library")

    def switch_view(self, index: int) -> None:
        self._active_nav_idx = index
        self.stack.setCurrentIndex(index)
        for i, (btn, (_key, kind)) in enumerate(zip(self.nav_buttons, _NAV_DEFS)):
            active = i == index
            btn.setProperty("active", active)
            btn.setIcon(render_nav_icon(kind, active=active))
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        cur_view = self.stack.widget(index)
        if hasattr(cur_view, "on_activated"):
            cur_view.on_activated()

    def ensure_root(self) -> Optional[Root]:
        if self.root.ready():
            return self.root
        if self.root.check_nopasswd():
            return self.root
        pw, ok = QtWidgets.QInputDialog.getText(
            self,
            APP_TITLE,
            tr(self.lang, "sudo_prompt"),
            QtWidgets.QLineEdit.EchoMode.Password,
        )
        if not ok or not pw:
            return None
        if not self.root.validate(pw):
            QtWidgets.QMessageBox.warning(self, APP_TITLE, "Invalid sudo password.")
            return None
        return self.root

    def run_async(
        self,
        title: str,
        fn: Callable,
        on_done: Optional[Callable] = None,
        on_error: Optional[Callable[[str], None]] = None,
    ) -> None:
        modal = ModernProgressModal(title, tr(self.lang, "working"), self)
        worker = AsyncWorker(fn, self)
        self._workers.append(worker)
        outcome: dict = {"ok": False, "res": None, "err": ""}

        worker.log_line.connect(modal.set_message)

        def _ok(res):
            outcome["ok"] = True
            outcome["res"] = res
            modal.accept()

        def _fail(err: str):
            outcome["ok"] = False
            outcome["err"] = err
            modal.reject()

        worker.finished_ok.connect(_ok)
        worker.failed.connect(_fail)
        worker.start()
        modal.exec()
        worker.wait(500)
        if worker in self._workers:
            self._workers.remove(worker)
        # Ensure the progress modal releases its Wayland/XWayland input grab completely
        # before opening any follow-up QMessageBox or rebuilding large UI grids.
        modal.close()
        modal.deleteLater()
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.processEvents()

        if outcome["ok"]:
            if on_done:
                on_done(outcome["res"])
        else:
            QtWidgets.QMessageBox.critical(self, APP_TITLE, outcome["err"])
            if on_error:
                on_error(outcome["err"])

    def _update_sidebar_nas_card(self, nas_state: Optional[bool]) -> None:
        self._last_nas_state = nas_state
        shares = self.cfg.get("shares", [])
        if shares:
            proto = PROTO_LABEL.get(shares[0].get("protocol", "nfs"), "NFS")
            self.nas_proto_chip.setText(proto)
            self.nas_proto_chip.setVisible(True)
            self.nas_ip_lbl.setText(self.cfg.get("nas_ip") or "—")
        else:
            self.nas_proto_chip.setVisible(False)
            self.nas_ip_lbl.setText(tr(self.lang, "nas_unconfigured"))

        if nas_state is True:
            self.nas_dot.setStyleSheet("color: #22c55e; font-size: 11px;")
            self.nas_state_lbl.setText(tr(self.lang, "nas_online"))
        elif nas_state is False:
            self.nas_dot.setStyleSheet("color: #f59e0b; font-size: 11px;")
            self.nas_state_lbl.setText(tr(self.lang, "nas_offline"))
        else:
            self.nas_dot.setStyleSheet("color: #64748b; font-size: 11px;")
            self.nas_state_lbl.setText(tr(self.lang, "nas_unconfigured"))

    def refresh_status(self) -> None:
        worker = AsyncWorker(lambda log: get_status(log, self.cfg), self)
        self._workers.append(worker)

        def _ok(st: dict):
            if worker in self._workers:
                self._workers.remove(worker)
            self._update_sidebar_nas_card(st.get("nas"))
            self.view_nas.rebuild_cards(st)
            self.view_saves.set_autosync_active(bool(st.get("autosync_active")))

        def _fail(_err):
            if worker in self._workers:
                self._workers.remove(worker)

        worker.finished_ok.connect(_ok)
        worker.failed.connect(_fail)
        worker.start()

    def _check_updates_bg(self) -> None:
        worker = AsyncWorker(lambda log: _check_updates_silent(log), self)
        self._workers.append(worker)

        def _ok(info):
            if worker in self._workers:
                self._workers.remove(worker)
            if info and info.get("available"):
                self._update_info = info
                self.btn_update.setText(tr(self.lang, "btn_update", ver=info["latest"]))
                self.btn_update.setVisible(True)

        worker.finished_ok.connect(_ok)
        worker.start()

    def _on_update(self) -> None:
        if not self._update_info:
            return
        self.run_async(
            tr(self.lang, "btn_update", ver=self._update_info["latest"]),
            lambda log: perform_update(log, self._update_info),
            on_done=lambda _: QtWidgets.QMessageBox.information(self, APP_TITLE, "Update installed. Restart EmuNAS."),
        )

    def _show_logs(self) -> None:
        LogsDialog(self.lang, self).exec()

    def _refresh_lang_buttons(self) -> None:
        for b, code in ((self.btn_es, "es"), (self.btn_en, "en")):
            b.setProperty("active", self.lang == code)
            b.style().unpolish(b)
            b.style().polish(b)

    def _set_lang(self, new_lang: str) -> None:
        if new_lang and new_lang != self.cfg.get("lang"):
            self.cfg["lang"] = new_lang
            save_cfg(self.cfg)
            self._retranslate_all()

    def _retranslate_all(self) -> None:
        for i, (key, kind) in enumerate(_NAV_DEFS):
            self.nav_buttons[i].setText("  " + tr(self.lang, key))
            self.nav_buttons[i].setIcon(render_nav_icon(kind, active=(i == self._active_nav_idx)))
        self.btn_logs.setText(tr(self.lang, "btn_logs"))
        hw = detect_hardware_profile(self.cfg.get("hardware_profile", ""))
        self.hw_lbl.setText(tr(self.lang, "hw_deck" if hw == "steam_deck" else "hw_machine"))
        self._refresh_lang_buttons()
        self._update_sidebar_nas_card(self._last_nas_state)
        for v in (self.view_nas, self.view_emulators, self.view_steam, self.view_saves):
            if hasattr(v, "retranslate"):
                v.retranslate()
