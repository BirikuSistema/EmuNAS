"""View 1: Single-Emulation RW Space (Hero Connection Card + 2x2 Bento Grid + SetupWizard / EditShareDialog)."""
from pathlib import Path
from typing import Callable, Optional

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PyQt6 import QtCore, QtGui, QtWidgets

from ..config import (
    PROTO_LABEL,
    emulation_base_dir,
    get_max_saves_backups,
    get_saves_sync_interval,
    list_emulation_storage_locations,
    new_share,
    save_cfg,
)
from ..i18n import tr
from ..services.mounts import (
    apply_config,
    ensure_deps,
    guess_best_roms_subdir,
    is_net_mounted,
    migrate_emudeck_installation,
    repair,
    write_credentials,
)
from ..services.network import list_nfs_exports, list_smb_shares, probe_share, scan_network
from ..system import Root
from .theme import render_app_pixmap
from .widgets import ActionCard, FeatureChip, ShareSyncOptionsWidget, StatusPill, make_pointing_cursor


def _open_local_folder(path: Path) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(path)))
    except Exception:
        pass


class EditShareDialog(QtWidgets.QDialog):
    """Quick editor for the Emulation NAS connection with conditional SMB fields."""

    def __init__(self, cfg: dict, share: dict, ensure_root_fn: Callable[[], Optional[Root]], run_async: Callable, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.share = share
        self.ensure_root_fn = ensure_root_fn
        self.run_async = run_async
        self.lang = cfg.get("lang", "es")
        self.smb_password = ""
        self.setWindowTitle(tr(self.lang, "nas_edit_title"))
        self.setMinimumWidth(480)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)

        self.form = QtWidgets.QFormLayout()
        self.form.setSpacing(10)

        self.ed_name = QtWidgets.QLineEdit(share.get("name", "Emulation"))
        self.cb_proto = QtWidgets.QComboBox()
        self.cb_proto.addItems(["nfs", "smb"])
        self.cb_proto.setCurrentText(share.get("protocol", "nfs"))

        remote_row = QtWidgets.QHBoxLayout()
        self.ed_remote = QtWidgets.QLineEdit(share.get("remote", ""))
        self.btn_browse = QtWidgets.QPushButton(tr(self.lang, "btn_browse"))
        make_pointing_cursor(self.btn_browse)
        self.btn_browse.clicked.connect(self._browse_remote)
        remote_row.addWidget(self.ed_remote, 1)
        remote_row.addWidget(self.btn_browse)

        self.ed_subdir = QtWidgets.QLineEdit(share.get("subdir", "roms"))

        self.form.addRow("Nombre:" if self.lang == "es" else "Name:", self.ed_name)
        self.form.addRow(tr(self.lang, "nas_proto_label"), self.cb_proto)
        self.form.addRow(tr(self.lang, "nas_remote_label"), remote_row)
        self.form.addRow(tr(self.lang, "nas_subdir_label"), self.ed_subdir)

        self.ed_smb_user = QtWidgets.QLineEdit(cfg.get("smb_user", ""))
        self.ed_smb_pass = QtWidgets.QLineEdit()
        self.ed_smb_pass.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.ed_smb_pass.setPlaceholderText("••••••••" if cfg.get("smb_password_saved") else "")
        self.form.addRow(tr(self.lang, "nas_smb_user"), self.ed_smb_user)
        self.form.addRow(tr(self.lang, "nas_smb_pass"), self.ed_smb_pass)
        lay.addLayout(self.form)

        self.cb_proto.currentTextChanged.connect(self._toggle_smb_fields)
        self._toggle_smb_fields(self.cb_proto.currentText())

        self.opts = ShareSyncOptionsWidget(self.lang, share=share)
        lay.addWidget(self.opts)

        btns = QtWidgets.QHBoxLayout()
        btns.addStretch(1)
        btn_cancel = QtWidgets.QPushButton(tr(self.lang, "btn_cancel"))
        btn_save = QtWidgets.QPushButton(tr(self.lang, "btn_save"))
        btn_save.setObjectName("primaryBtn")
        make_pointing_cursor(btn_cancel)
        make_pointing_cursor(btn_save)
        btn_cancel.clicked.connect(self.reject)
        btn_save.clicked.connect(self._save)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_save)
        lay.addLayout(btns)

    def _toggle_smb_fields(self, proto: str) -> None:
        is_smb = proto.lower() == "smb"
        self.form.setRowVisible(self.ed_smb_user, is_smb)
        self.form.setRowVisible(self.ed_smb_pass, is_smb)

    def _browse_remote(self) -> None:
        nas_ip = self.cfg.get("nas_ip", "").strip()
        if not nas_ip:
            return
        proto = self.cb_proto.currentText()
        root = self.ensure_root_fn() if proto == "nfs" else None
        if proto == "nfs" and not root:
            return

        def _job(log):
            if proto == "nfs":
                return list_nfs_exports(log, root, nas_ip, ensure_deps_fn=ensure_deps, is_net_mounted_fn=is_net_mounted)
            return list_smb_shares(log, nas_ip, self.ed_smb_user.text().strip(), self.ed_smb_pass.text(), self.lang)

        def _done(items):
            if items:
                choice, ok = QtWidgets.QInputDialog.getItem(self, tr(self.lang, "nas_remote_label"), "", items, 0, False)
                if ok and choice:
                    self.ed_remote.setText(choice)

        self.run_async(tr(self.lang, "btn_browse"), _job, on_done=_done)

    def _save(self) -> None:
        self.share["name"] = self.ed_name.text().strip() or self.share.get("name", "Emulation")
        self.share["protocol"] = self.cb_proto.currentText()
        self.share["remote"] = self.ed_remote.text().strip()
        self.share["subdir"] = self.ed_subdir.text().strip().strip("/")
        self.cfg["smb_user"] = self.ed_smb_user.text().strip()
        self.opts.apply_to_share(self.share)
        self.smb_password = self.ed_smb_pass.text()
        self.accept()


class SetupWizard(QtWidgets.QDialog):
    """Async 2-step NAS connection wizard with conditional SMB fields and single RW Emulation setup."""

    def __init__(self, cfg: dict, ensure_root_fn: Callable[[], Optional[Root]], run_async: Callable, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.ensure_root_fn = ensure_root_fn
        self.run_async = run_async
        self.lang = cfg.get("lang", "es")
        self.share = new_share("Emulation", "nfs")
        self.smb_password = ""
        self.init_mode = "import_existing"
        self.setWindowTitle(tr(self.lang, "nas_wizard_title"))
        self.setMinimumWidth(540)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 20)
        lay.setSpacing(14)

        step_row = QtWidgets.QHBoxLayout()
        self.lbl_s1 = StatusPill(tr(self.lang, "step_1"), "blue")
        self.lbl_sep = QtWidgets.QLabel("──")
        self.lbl_sep.setStyleSheet("color: #64748b;")
        self.lbl_s2 = StatusPill(tr(self.lang, "step_2"), "muted")
        step_row.addWidget(self.lbl_s1)
        step_row.addWidget(self.lbl_sep)
        step_row.addWidget(self.lbl_s2)
        step_row.addStretch(1)
        lay.addLayout(step_row)

        self.stack = QtWidgets.QStackedWidget()
        lay.addWidget(self.stack, 1)

        # Step 1: NAS Connection
        p1 = QtWidgets.QWidget()
        self.f1 = QtWidgets.QFormLayout(p1)
        self.f1.setSpacing(10)

        has_shares = bool(cfg.get("shares"))
        ip_row = QtWidgets.QHBoxLayout()
        self.ed_ip = QtWidgets.QLineEdit(cfg.get("nas_ip", "") if has_shares else "")
        self.ed_ip.setPlaceholderText("192.168.1.100")
        self.btn_scan = QtWidgets.QPushButton(tr(self.lang, "nas_scan_btn"))
        make_pointing_cursor(self.btn_scan)
        self.btn_scan.clicked.connect(self._scan_lan)
        ip_row.addWidget(self.ed_ip, 1)
        ip_row.addWidget(self.btn_scan)

        self.cb_proto = QtWidgets.QComboBox()
        self.cb_proto.addItems(["nfs", "smb"])

        rem_row = QtWidgets.QHBoxLayout()
        self.ed_remote = QtWidgets.QLineEdit("")
        self.ed_remote.setPlaceholderText("/volume1/Emulation")
        self.btn_browse = QtWidgets.QPushButton(tr(self.lang, "btn_browse"))
        make_pointing_cursor(self.btn_browse)
        self.btn_browse.clicked.connect(self._browse_shares)
        rem_row.addWidget(self.ed_remote, 1)
        rem_row.addWidget(self.btn_browse)

        self.ed_smb_user = QtWidgets.QLineEdit(cfg.get("smb_user", "") if has_shares else "")
        self.ed_smb_pass = QtWidgets.QLineEdit()
        self.ed_smb_pass.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)

        self.f1.addRow(tr(self.lang, "nas_host_label"), ip_row)
        self.f1.addRow(tr(self.lang, "nas_proto_label"), self.cb_proto)
        self.f1.addRow(tr(self.lang, "nas_remote_label"), rem_row)
        self.f1.addRow(tr(self.lang, "nas_smb_user"), self.ed_smb_user)
        self.f1.addRow(tr(self.lang, "nas_smb_pass"), self.ed_smb_pass)
        self.cb_proto.currentTextChanged.connect(self._toggle_smb_fields)
        self._toggle_smb_fields(self.cb_proto.currentText())
        self.stack.addWidget(p1)

        # Step 2: Folders, Local Emulation Path, Options & Init Mode
        p2 = QtWidgets.QWidget()
        v2 = QtWidgets.QVBoxLayout(p2)
        v2.setSpacing(10)
        f2 = QtWidgets.QFormLayout()
        self.ed_name = QtWidgets.QLineEdit("Emulation")
        self.ed_subdir = QtWidgets.QLineEdit("roms")
        self.ed_subdir.setPlaceholderText("roms")

        emu_row = QtWidgets.QHBoxLayout()
        self.cb_emu_dir = QtWidgets.QComboBox()
        self.cb_emu_dir.setEditable(True)
        cur_base = str(emulation_base_dir(cfg))
        locs = list_emulation_storage_locations()
        for lbl, path_str in locs:
            self.cb_emu_dir.addItem(f"{lbl}  —  {path_str}", path_str)
        match_idx = self.cb_emu_dir.findData(cur_base)
        if match_idx >= 0:
            self.cb_emu_dir.setCurrentIndex(match_idx)
        else:
            self.cb_emu_dir.setEditText(cur_base)
        self.btn_emu_browse = QtWidgets.QPushButton(tr(self.lang, "btn_browse"))
        make_pointing_cursor(self.btn_emu_browse)
        self.btn_emu_browse.clicked.connect(self._browse_emu_dir)
        emu_row.addWidget(self.cb_emu_dir, 1)
        emu_row.addWidget(self.btn_emu_browse)

        self.cb_init_mode = QtWidgets.QComboBox()
        self.cb_init_mode.addItem(tr(self.lang, "init_import"), "import_existing")
        self.cb_init_mode.addItem(tr(self.lang, "init_backup_fresh"), "backup_fresh")
        self.cb_init_mode.addItem(tr(self.lang, "init_clean_fresh"), "clean_fresh")

        f2.addRow("Nombre:" if self.lang == "es" else "Name:", self.ed_name)
        f2.addRow(tr(self.lang, "nas_subdir_label"), self.ed_subdir)
        f2.addRow(tr(self.lang, "emu_dir_label"), emu_row)
        f2.addRow(tr(self.lang, "init_mode_label"), self.cb_init_mode)
        v2.addLayout(f2)
        self.opts = ShareSyncOptionsWidget(self.lang)
        v2.addWidget(self.opts)
        v2.addStretch(1)
        self.stack.addWidget(p2)

        nav = QtWidgets.QHBoxLayout()
        self.btn_back = QtWidgets.QPushButton(tr(self.lang, "btn_back"))
        self.btn_back.setVisible(False)
        self.btn_next = QtWidgets.QPushButton(tr(self.lang, "btn_next"))
        self.btn_next.setObjectName("primaryBtn")
        btn_cancel = QtWidgets.QPushButton(tr(self.lang, "btn_cancel"))
        for b in (self.btn_back, self.btn_next, btn_cancel):
            make_pointing_cursor(b)
        btn_cancel.clicked.connect(self.reject)
        self.btn_back.clicked.connect(self._go_back)
        self.btn_next.clicked.connect(self._go_next)
        nav.addWidget(btn_cancel)
        nav.addStretch(1)
        nav.addWidget(self.btn_back)
        nav.addWidget(self.btn_next)
        lay.addLayout(nav)

    def _toggle_smb_fields(self, proto: str) -> None:
        is_smb = proto.lower() == "smb"
        self.f1.setRowVisible(self.ed_smb_user, is_smb)
        self.f1.setRowVisible(self.ed_smb_pass, is_smb)

    def _scan_lan(self) -> None:
        def _done(found):
            if not found:
                QtWidgets.QMessageBox.information(self, "EmuNAS", "No NAS found on LAN.")
                return
            labels = [f"{r['ip']} ({r['host'] or 'NAS'}) [{'NFS' if r['nfs'] else ''} {'SMB' if r['smb'] else ''}]" for r in found]
            choice, ok = QtWidgets.QInputDialog.getItem(self, tr(self.lang, "nas_scan_btn"), "", labels, 0, False)
            if ok and choice:
                idx = labels.index(choice)
                self.ed_ip.setText(found[idx]["ip"])
                self.cb_proto.setCurrentText("nfs" if found[idx]["nfs"] else "smb")

        self.run_async(tr(self.lang, "nas_scan_btn"), lambda log: scan_network(log, self.cfg.get("steam_ip", "")), on_done=_done)

    def _browse_shares(self) -> None:
        ip = self.ed_ip.text().strip()
        if not ip:
            return
        proto = self.cb_proto.currentText()
        root = self.ensure_root_fn() if proto == "nfs" else None
        if proto == "nfs" and not root:
            return

        def _job(log):
            if proto == "nfs":
                return list_nfs_exports(log, root, ip, ensure_deps_fn=ensure_deps, is_net_mounted_fn=is_net_mounted)
            return list_smb_shares(log, ip, self.ed_smb_user.text().strip(), self.ed_smb_pass.text(), self.lang)

        def _done(items):
            if items:
                choice, ok = QtWidgets.QInputDialog.getItem(self, tr(self.lang, "nas_remote_label"), "", items, 0, False)
                if ok and choice:
                    self.ed_remote.setText(choice)

        self.run_async(tr(self.lang, "btn_browse"), _job, on_done=_done)

    def _browse_emu_dir(self) -> None:
        chosen = QtWidgets.QFileDialog.getExistingDirectory(self, tr(self.lang, "emu_dir_label"), str(emulation_base_dir(self.cfg).parent))
        if chosen:
            p = Path(chosen)
            if p.name.lower() != "emulation":
                p = p / "Emulation"
            idx = self.cb_emu_dir.findData(str(p))
            if idx >= 0:
                self.cb_emu_dir.setCurrentIndex(idx)
            else:
                self.cb_emu_dir.addItem(str(p), str(p))
                self.cb_emu_dir.setCurrentIndex(self.cb_emu_dir.count() - 1)

    def _go_back(self) -> None:
        self.stack.setCurrentIndex(0)
        self.lbl_s1.set_tone("blue")
        self.lbl_s2.set_tone("muted")
        self.btn_back.setVisible(False)
        self.btn_next.setText(tr(self.lang, "btn_next"))

    def _go_next(self) -> None:
        if self.stack.currentIndex() == 0:
            nas_ip = self.ed_ip.text().strip()
            if not nas_ip or not self.ed_remote.text().strip():
                return
            self.cfg["nas_ip"] = nas_ip
            self.cfg["smb_user"] = self.ed_smb_user.text().strip()
            self.smb_password = self.ed_smb_pass.text()
            self.share["protocol"] = self.cb_proto.currentText()
            self.share["remote"] = self.ed_remote.text().strip()

            root = self.ensure_root_fn()
            if not root:
                return

            def _probe(log):
                return probe_share(
                    log,
                    root,
                    self.cfg,
                    self.share,
                    self.smb_password,
                    ensure_deps_fn=ensure_deps,
                    write_credentials_fn=write_credentials,
                    is_net_mounted_fn=is_net_mounted,
                )

            def _on_probed(res):
                self.share["vers"] = res.get("vers")
                self.share["remote"] = res.get("remote") or self.share["remote"]
                tree = res.get("tree") or {}
                guessed = guess_best_roms_subdir(tree)
                self.ed_subdir.setText(guessed if guessed or tree.get(".") else "roms")
                self.stack.setCurrentIndex(1)
                self.lbl_s1.set_tone("green")
                self.lbl_s2.set_tone("blue")
                self.btn_back.setVisible(True)
                self.btn_next.setText(tr(self.lang, "btn_finish"))

            self.run_async(tr(self.lang, "nas_probe_btn"), _probe, on_done=_on_probed)
        else:
            self.share["name"] = self.ed_name.text().strip() or "Emulation"
            self.share["subdir"] = self.ed_subdir.text().strip().strip("/")
            sel_data = self.cb_emu_dir.currentData()
            emu_txt = sel_data if (sel_data and self.cb_emu_dir.currentText().endswith(str(sel_data))) else self.cb_emu_dir.currentText().strip()
            if emu_txt:
                p = Path(emu_txt).expanduser()
                self.cfg["roms_path"] = str(p if p.name.lower() == "roms" else (p / "roms"))
            self.init_mode = self.cb_init_mode.currentData() or "import_existing"
            self.opts.apply_to_share(self.share)
            self.accept()


class NasView(QtWidgets.QWidget):
    """View 1: Single Emulation NAS space (Hero Connection Card + 2x2 Bento Grid)."""

    def __init__(
        self,
        get_cfg: Callable[[], dict],
        run_async: Callable,
        ensure_root_fn: Callable[[], Optional[Root]],
        refresh_status_fn: Callable,
        on_navigate: Optional[Callable[[int], None]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.get_cfg = get_cfg
        self.run_async = run_async
        self.ensure_root_fn = ensure_root_fn
        self.refresh_status_fn = refresh_status_fn
        self.on_navigate = on_navigate
        self._last_status: dict = {}

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(26, 22, 26, 22)
        lay.setSpacing(16)

        # Clean 1-line header
        hdr = QtWidgets.QHBoxLayout()
        self.lbl_title = QtWidgets.QLabel()
        self.lbl_title.setObjectName("viewTitle")
        hdr.addWidget(self.lbl_title, 1)

        self.btn_repair = QtWidgets.QPushButton()
        self.btn_edit = QtWidgets.QPushButton()
        self.btn_connect = QtWidgets.QPushButton()
        self.btn_connect.setObjectName("primaryBtn")
        for b in (self.btn_repair, self.btn_edit, self.btn_connect):
            make_pointing_cursor(b)
        self.btn_repair.clicked.connect(self._on_repair)
        self.btn_edit.clicked.connect(self._on_edit_current)
        self.btn_connect.clicked.connect(self._on_add)
        hdr.addWidget(self.btn_repair)
        hdr.addWidget(self.btn_edit)
        hdr.addWidget(self.btn_connect)
        lay.addLayout(hdr)

        self.mig_banner = QtWidgets.QFrame()
        self.mig_banner.setObjectName("bannerCard")
        mig_lay = QtWidgets.QHBoxLayout(self.mig_banner)
        self.lbl_mig = QtWidgets.QLabel()
        self.btn_mig = QtWidgets.QPushButton()
        self.btn_mig.setObjectName("primaryBtn")
        make_pointing_cursor(self.btn_mig)
        self.btn_mig.clicked.connect(self._on_migrate)
        mig_lay.addWidget(self.lbl_mig, 1)
        mig_lay.addWidget(self.btn_mig)
        self.mig_banner.setVisible(False)
        lay.addWidget(self.mig_banner)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        self.cards_host = QtWidgets.QWidget()
        self.cards_lay = QtWidgets.QVBoxLayout(self.cards_host)
        self.cards_lay.setContentsMargins(0, 0, 0, 0)
        self.cards_lay.setSpacing(16)
        self.cards_lay.addStretch(1)
        scroll.setWidget(self.cards_host)
        lay.addWidget(scroll, 1)

        self.retranslate()

    def retranslate(self) -> None:
        lang = self.get_cfg().get("lang", "es")
        self.lbl_title.setText(tr(lang, "nas_title"))
        self.btn_repair.setText(tr(lang, "btn_repair"))
        self.btn_edit.setText(tr(lang, "btn_edit"))
        self.btn_connect.setText(tr(lang, "nas_add_btn"))
        self.btn_mig.setText(tr(lang, "migration_btn"))
        self.rebuild_cards(self._last_status)

    def _make_bento_card(
        self,
        title: str,
        badge_text: str,
        badge_tone: str,
        detail: str,
        action_text: str,
        on_action: Callable[[], None],
    ) -> ActionCard:
        card = ActionCard()
        cl = QtWidgets.QVBoxLayout(card)
        cl.setContentsMargins(18, 16, 18, 16)
        cl.setSpacing(10)

        top = QtWidgets.QHBoxLayout()
        lbl_t = QtWidgets.QLabel(title)
        lbl_t.setStyleSheet("font-size: 14px; font-weight: 700; color: #f1f5f9;")
        pill = StatusPill(badge_text, badge_tone)
        top.addWidget(lbl_t)
        top.addStretch(1)
        top.addWidget(pill)
        cl.addLayout(top)

        lbl_d = QtWidgets.QLabel(detail)
        lbl_d.setStyleSheet("color: #94a3b8; font-size: 12px;")
        lbl_d.setWordWrap(True)
        cl.addWidget(lbl_d)

        cl.addStretch(1)
        btn_link = QtWidgets.QPushButton(action_text)
        btn_link.setObjectName("linkBtn")
        make_pointing_cursor(btn_link)
        btn_link.clicked.connect(on_action)
        cl.addWidget(btn_link, alignment=QtCore.Qt.AlignmentFlag.AlignLeft)
        return card

    def rebuild_cards(self, status: Optional[dict] = None) -> None:
        if status is not None:
            self._last_status = status
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        shares = cfg.get("shares", [])[:1]

        self.btn_repair.setVisible(bool(shares))
        self.btn_edit.setVisible(bool(shares))
        self.btn_connect.setVisible(not bool(shares))

        mig = (self._last_status or {}).get("migration_target")
        if mig:
            self.lbl_mig.setText(tr(lang, "migration_banner", path=mig))
            self.mig_banner.setVisible(True)
        else:
            self.mig_banner.setVisible(False)

        while self.cards_lay.count() > 1:
            item = self.cards_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not shares:
            empty_card = ActionCard()
            el = QtWidgets.QVBoxLayout(empty_card)
            el.setContentsMargins(32, 44, 32, 44)
            el.setSpacing(14)
            el.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)

            ico = QtWidgets.QLabel()
            ico.setPixmap(render_app_pixmap(56))
            ico.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            el.addWidget(ico)

            txt = QtWidgets.QLabel(tr(lang, "nas_empty"))
            txt.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            txt.setStyleSheet("color: #94a3b8; font-size: 13px;")
            el.addWidget(txt)

            btn = QtWidgets.QPushButton(tr(lang, "nas_add_btn"))
            btn.setObjectName("primaryBtn")
            make_pointing_cursor(btn)
            btn.clicked.connect(self._on_add)
            el.addWidget(btn, alignment=QtCore.Qt.AlignmentFlag.AlignCenter)

            self.cards_lay.insertWidget(0, empty_card)
            return

        s = shares[0]
        share_states = (self._last_status or {}).get("shares", {})
        st_info = share_states.get(s["id"], {})
        mounted = bool(st_info.get("mounted", False))
        emu_base = emulation_base_dir(cfg)
        proto_str = PROTO_LABEL.get(s.get("protocol", "nfs"), "NFS")

        # Hero Connection Card (never exposes /mounts/NAS/)
        hero = ActionCard()
        hl = QtWidgets.QVBoxLayout(hero)
        hl.setContentsMargins(20, 18, 20, 18)
        hl.setSpacing(12)

        h_top = QtWidgets.QHBoxLayout()
        h_top.setSpacing(10)
        pill_conn = StatusPill(
            ("● " + tr(lang, "nas_connected_rw")) if mounted else ("○ " + tr(lang, "nas_disconnected")),
            "green" if mounted else "amber",
        )
        proto_chip = FeatureChip(proto_str, "blue")
        name_lbl = QtWidgets.QLabel(s.get("name", "Emulation"))
        name_lbl.setStyleSheet("font-size: 16px; font-weight: 700; color: #f1f5f9;")
        h_top.addWidget(name_lbl)
        h_top.addWidget(pill_conn)
        h_top.addWidget(proto_chip)
        h_top.addStretch(1)

        btn_unlink = QtWidgets.QPushButton(tr(lang, "btn_unlink"))
        btn_unlink.setObjectName("dangerBtn")
        make_pointing_cursor(btn_unlink)
        btn_unlink.clicked.connect(lambda: self._on_delete(s))
        h_top.addWidget(btn_unlink)
        hl.addLayout(h_top)

        meta_row = QtWidgets.QHBoxLayout()
        meta_row.setSpacing(28)
        srv_box = QtWidgets.QVBoxLayout()
        srv_box.setSpacing(2)
        srv_k = QtWidgets.QLabel(tr(lang, "nas_server_label"))
        srv_k.setStyleSheet("color: #64748b; font-size: 11px; font-weight: 600;")
        srv_v = QtWidgets.QLabel(f"{cfg.get('nas_ip', '')}:{s.get('remote', '')}")
        srv_v.setStyleSheet("color: #e2e8f0; font-size: 13px; font-weight: 500;")
        srv_box.addWidget(srv_k)
        srv_box.addWidget(srv_v)

        loc_box = QtWidgets.QVBoxLayout()
        loc_box.setSpacing(2)
        loc_k = QtWidgets.QLabel(tr(lang, "nas_local_label"))
        loc_k.setStyleSheet("color: #64748b; font-size: 11px; font-weight: 600;")
        loc_v = QtWidgets.QLabel(str(emu_base))
        loc_v.setStyleSheet("color: #e2e8f0; font-size: 13px; font-weight: 500;")
        loc_box.addWidget(loc_k)
        loc_box.addWidget(loc_v)

        meta_row.addLayout(srv_box)
        meta_row.addLayout(loc_box)
        meta_row.addStretch(1)
        hl.addLayout(meta_row)
        self.cards_lay.insertWidget(0, hero)

        # 2x2 Bento Grid
        bento_host = QtWidgets.QWidget()
        bento = QtWidgets.QGridLayout(bento_host)
        bento.setContentsMargins(0, 0, 0, 0)
        bento.setSpacing(14)

        interval = get_saves_sync_interval(cfg)
        max_baks = get_max_saves_backups(cfg)
        saves_on = bool(s.get("sync_saves"))
        bios_on = bool(s.get("sync_bios"))
        media_on = bool(s.get("sync_media"))

        card_roms = self._make_bento_card(
            tr(lang, "nas_bento_roms"),
            tr(lang, "nas_status_roms_nas"),
            "blue",
            str(emu_base / "roms"),
            tr(lang, "btn_open_folder"),
            lambda p=(emu_base / "roms"): _open_local_folder(p),
        )
        card_saves = self._make_bento_card(
            tr(lang, "nas_bento_saves"),
            tr(lang, "nas_status_saves_sync", mins=interval) if saves_on else tr(lang, "nas_status_saves_local"),
            "green" if saves_on else "muted",
            tr(lang, "nas_status_saves_sub", max_baks=max_baks),
            tr(lang, "nas_link_configure"),
            lambda: self.on_navigate(3) if self.on_navigate else None,
        )
        card_bios = self._make_bento_card(
            tr(lang, "nas_bento_bios"),
            tr(lang, "nas_status_bios_nas") if bios_on else tr(lang, "nas_status_bios_local"),
            "blue" if bios_on else "muted",
            str(emu_base / "bios"),
            tr(lang, "btn_open_folder"),
            lambda p=(emu_base / "bios"): _open_local_folder(p),
        )
        card_media = self._make_bento_card(
            tr(lang, "nas_bento_media"),
            tr(lang, "nas_status_media_nas") if media_on else tr(lang, "nas_status_media_local"),
            "purple" if media_on else "muted",
            "steamgrid/",
            tr(lang, "nas_link_library"),
            lambda: self.on_navigate(2) if self.on_navigate else None,
        )

        bento.addWidget(card_roms, 0, 0)
        bento.addWidget(card_saves, 0, 1)
        bento.addWidget(card_bios, 1, 0)
        bento.addWidget(card_media, 1, 1)
        self.cards_lay.insertWidget(1, bento_host)

    def _handle_apply_result(self, res: Optional[dict]) -> None:
        self.refresh_status_fn()
        if not isinstance(res, dict):
            return
        failed = [name for name, ok in res.get("results", []) if not ok]
        errs = list(res.get("errors", []))
        if failed or errs:
            lines = []
            if failed:
                lines.append("Mount failed: " + ", ".join(failed))
            lines.extend(errs)
            QtWidgets.QMessageBox.warning(self, "EmuNAS", "\n".join(lines))

    def _on_add(self) -> None:
        cfg = self.get_cfg()
        dlg = SetupWizard(cfg, self.ensure_root_fn, self.run_async, self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            cfg["shares"] = [dlg.share]
            save_cfg(cfg)
            root = self.ensure_root_fn()
            if root:
                self.run_async(
                    tr(cfg.get("lang", "es"), "working"),
                    lambda log: apply_config(log, root, cfg, dlg.smb_password or None, init_mode=dlg.init_mode),
                    on_done=self._handle_apply_result,
                )

    def _on_edit_current(self) -> None:
        shares = self.get_cfg().get("shares", [])
        if shares:
            self._on_edit(shares[0])

    def _on_edit(self, share: dict) -> None:
        cfg = self.get_cfg()
        dlg = EditShareDialog(cfg, share, self.ensure_root_fn, self.run_async, self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            save_cfg(cfg)
            root = self.ensure_root_fn()
            if root:
                self.run_async(
                    tr(cfg.get("lang", "es"), "working"),
                    lambda log: apply_config(log, root, cfg, dlg.smb_password or None),
                    on_done=self._handle_apply_result,
                )

    def _on_delete(self, share: dict) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        msg = (
            f"¿Desvincular «{share['name']}» del NAS?"
            if lang == "es"
            else f"Unlink NAS folder «{share['name']}»?"
        )
        if QtWidgets.QMessageBox.question(self, "EmuNAS", msg) != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        cfg["shares"] = []
        save_cfg(cfg)
        root = self.ensure_root_fn()
        if root:
            self.run_async(
                tr(lang, "working"),
                lambda log: apply_config(log, root, cfg),
                on_done=lambda _: self.refresh_status_fn(),
            )
        else:
            self.rebuild_cards()

    def _on_repair(self) -> None:
        cfg = self.get_cfg()
        root = self.ensure_root_fn()
        if root:
            self.run_async(
                tr(cfg.get("lang", "es"), "btn_repair"),
                lambda log: repair(log, root, cfg),
                on_done=self._handle_apply_result,
            )

    def _on_migrate(self) -> None:
        cfg = self.get_cfg()
        target = (self._last_status or {}).get("migration_target")
        if target:
            self.run_async(
                tr(cfg.get("lang", "es"), "working"),
                lambda log: migrate_emudeck_installation(log, cfg, target),
                on_done=self._handle_apply_result,
            )
