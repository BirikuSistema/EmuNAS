"""View 4: Saves & Backups management with configurable sync interval (min) & backup limit (1..200)."""
from typing import Callable, Optional

try:
    from PySide6 import QtWidgets
except ImportError:  # pragma: no cover
    from PyQt6 import QtWidgets

from ..config import (
    detect_saves_path,
    get_max_saves_backups,
    get_saves_sync_interval,
    save_cfg,
)
from ..emulators import get_all_emulators
from ..i18n import tr
from ..services.mounts import is_net_mounted, update_saves_sync_timer
from ..config import share_mountpoint
from ..services.saves import (
    _saves_nas_backups_dir,
    create_saves_backup,
    delete_saves_backup,
    list_saves_backups,
    prune_backups_to_limit,
    restore_saves_backup,
    sync_saves_for_share,
)
from ..system import Root
from .widgets import ActionCard, AsyncWorker, StatusPill, make_pointing_cursor


def _fmt_size(b: int) -> str:
    if b < 1024:
        return f"{b} B"
    if b < 1024 * 1024:
        return f"{b / 1024:.0f} KB"
    return f"{b / (1024 * 1024):.1f} MB"


class SavesView(QtWidgets.QWidget):
    """View 4: Live auto-sync interval & backup retention policy, bidirectional sync, and backups table."""

    def __init__(
        self,
        get_cfg: Callable[[], dict],
        run_async: Callable,
        ensure_root_fn: Optional[Callable[[], Optional[Root]]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.get_cfg = get_cfg
        self.run_async = run_async
        self.ensure_root_fn = ensure_root_fn
        self._autosync_active = False
        self._items: list[dict] = []
        self._bg_workers: list[AsyncWorker] = []
        self._loaded = False

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(26, 22, 26, 22)
        lay.setSpacing(14)

        # Clean 1-line header
        hdr = QtWidgets.QHBoxLayout()
        hdr.setSpacing(8)
        self.lbl_title = QtWidgets.QLabel()
        self.lbl_title.setObjectName("viewTitle")
        self.pill_timer = StatusPill("", "muted")
        hdr.addWidget(self.lbl_title)
        hdr.addWidget(self.pill_timer)
        hdr.addStretch(1)

        self.btn_bak = QtWidgets.QPushButton()
        self.btn_sync = QtWidgets.QPushButton()
        self.btn_sync.setObjectName("primaryBtn")
        for b in (self.btn_bak, self.btn_sync):
            make_pointing_cursor(b)
        self.btn_bak.clicked.connect(self._manual_backup)
        self.btn_sync.clicked.connect(lambda: self._sync("auto"))
        hdr.addWidget(self.btn_bak)
        hdr.addWidget(self.btn_sync)
        lay.addLayout(hdr)

        # Controls + Policy bar
        ctrl_card = ActionCard()
        ctrl_l = QtWidgets.QHBoxLayout(ctrl_card)
        ctrl_l.setContentsMargins(14, 12, 14, 12)
        ctrl_l.setSpacing(10)

        self.cb_emu = QtWidgets.QComboBox()
        self.cb_emu.setMinimumWidth(160)
        self.cb_emu.currentIndexChanged.connect(lambda _i: self._render_table())
        self.btn_up = QtWidgets.QPushButton()
        self.btn_down = QtWidgets.QPushButton()
        self.btn_refresh = QtWidgets.QPushButton()
        for b in (self.btn_up, self.btn_down, self.btn_refresh):
            make_pointing_cursor(b)
        self.btn_up.clicked.connect(lambda: self._sync("upload"))
        self.btn_down.clicked.connect(lambda: self._sync("download"))
        self.btn_refresh.clicked.connect(self.refresh_table_async)

        ctrl_l.addWidget(self.cb_emu)
        ctrl_l.addWidget(self.btn_up)
        ctrl_l.addWidget(self.btn_down)
        ctrl_l.addWidget(self.btn_refresh)
        ctrl_l.addStretch(1)

        self.lbl_interval = QtWidgets.QLabel()
        self.lbl_interval.setStyleSheet("color: #94a3b8; font-size: 12px;")
        self.spin_interval = QtWidgets.QSpinBox()
        self.spin_interval.setRange(1, 360)
        self.spin_interval.setValue(get_saves_sync_interval(self.get_cfg()))

        self.lbl_keep = QtWidgets.QLabel()
        self.lbl_keep.setStyleSheet("color: #94a3b8; font-size: 12px;")
        self.spin_keep = QtWidgets.QSpinBox()
        self.spin_keep.setRange(1, 200)
        self.spin_keep.setValue(get_max_saves_backups(self.get_cfg()))

        self.btn_apply_policy = QtWidgets.QPushButton()
        make_pointing_cursor(self.btn_apply_policy)
        self.btn_apply_policy.clicked.connect(self._apply_policy)

        ctrl_l.addWidget(self.lbl_interval)
        ctrl_l.addWidget(self.spin_interval)
        ctrl_l.addWidget(self.lbl_keep)
        ctrl_l.addWidget(self.spin_keep)
        ctrl_l.addWidget(self.btn_apply_policy)
        lay.addWidget(ctrl_card)

        # Backups Table
        self.table = QtWidgets.QTableWidget(0, 5)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.table, 1)

        self.retranslate()

    def on_activated(self) -> None:
        self._loaded = True
        cfg = self.get_cfg()
        self.spin_interval.setValue(get_saves_sync_interval(cfg))
        self.spin_keep.setValue(get_max_saves_backups(cfg))
        self.refresh_emulator_filter([e.id for e in get_all_emulators(cfg)])
        self._update_timer_pill()
        self.refresh_table_async()

    def retranslate(self) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        self.lbl_title.setText(tr(lang, "saves_title"))
        self.btn_sync.setText(tr(lang, "saves_sync_now"))
        self.btn_up.setText(tr(lang, "saves_upload"))
        self.btn_down.setText(tr(lang, "saves_download"))
        self.btn_bak.setText(tr(lang, "saves_manual_bak"))
        self.btn_refresh.setText(tr(lang, "btn_refresh"))
        self.lbl_interval.setText(tr(lang, "saves_interval_label"))
        self.spin_interval.setSuffix(tr(lang, "saves_min_suffix"))
        self.lbl_keep.setText(tr(lang, "saves_keep_label"))
        self.spin_keep.setSuffix(tr(lang, "saves_bak_suffix"))
        self.btn_apply_policy.setText(tr(lang, "btn_apply"))
        self.table.setHorizontalHeaderLabels([
            tr(lang, "col_date"),
            tr(lang, "col_origin"),
            tr(lang, "col_kind"),
            tr(lang, "col_size"),
            tr(lang, "col_actions"),
        ])
        self._update_timer_pill()
        self.refresh_emulator_filter([e.id for e in get_all_emulators(cfg)])
        self._render_table()

    def set_autosync_active(self, active: bool) -> None:
        self._autosync_active = active
        self._update_timer_pill()

    def _update_timer_pill(self) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        mins = get_saves_sync_interval(cfg)
        if self._autosync_active:
            self.pill_timer.set_tone("green", "● " + tr(lang, "saves_autosync_on", mins=mins))
        else:
            self.pill_timer.set_tone("muted", "○ " + tr(lang, "saves_autosync_off"))

    def refresh_emulator_filter(self, emulator_ids: Optional[list[str]] = None) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        cur = self.cb_emu.currentData()
        self.cb_emu.clear()
        self.cb_emu.addItem(tr(lang, "saves_filter_all"), "")
        for eid in (emulator_ids or []):
            self.cb_emu.addItem(eid.upper(), eid)
        if cur:
            idx = self.cb_emu.findData(cur)
            if idx >= 0:
                self.cb_emu.setCurrentIndex(idx)

    def _apply_policy(self) -> None:
        cfg = self.get_cfg()
        old_interval = get_saves_sync_interval(cfg)
        new_interval = self.spin_interval.value()
        new_keep = self.spin_keep.value()

        cfg["saves_sync_interval_min"] = new_interval
        cfg["max_saves_backups"] = new_keep
        save_cfg(cfg)
        prune_backups_to_limit(cfg, require_mounted=True)
        self._update_timer_pill()

        interval_changed = new_interval != old_interval
        has_saves_share = any(s.get("sync_saves") for s in cfg.get("shares", [])[:1])
        if interval_changed and (self._autosync_active or has_saves_share) and self.ensure_root_fn:
            root = self.ensure_root_fn()
            if root:
                self.run_async(
                    tr(cfg.get("lang", "es"), "working"),
                    lambda _log: update_saves_sync_timer(root, cfg),
                    on_done=lambda _: (self._update_timer_pill(), self.refresh_table_async()),
                )
                return

        self.refresh_table_async()

    def refresh_table_async(self) -> None:
        cfg = self.get_cfg()
        worker = AsyncWorker(lambda _log: list_saves_backups(cfg, require_mounted=True), self)
        self._bg_workers.append(worker)

        def _done(items: list[dict]):
            if worker in self._bg_workers:
                self._bg_workers.remove(worker)
            self._items = items
            self._render_table()

        worker.finished_ok.connect(_done)
        worker.failed.connect(lambda _e: self._bg_workers.remove(worker) if worker in self._bg_workers else None)
        worker.start()

    def _render_table(self) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        emu_flt = (self.cb_emu.currentData() or "").strip().lower()
        items = [
            it for it in self._items
            if not emu_flt or f"_{emu_flt}_" in it["name"].lower()
        ]
        self.table.setRowCount(len(items))
        for row, item in enumerate(items):
            self.table.setItem(row, 0, QtWidgets.QTableWidgetItem(item["date"]))

            orig_wrap = QtWidgets.QWidget()
            ol = QtWidgets.QHBoxLayout(orig_wrap)
            ol.setContentsMargins(6, 4, 6, 4)
            ol.addWidget(StatusPill(item["location"], "blue" if item["origin"] == "nas" else "green"))
            self.table.setCellWidget(row, 1, orig_wrap)

            kind_wrap = QtWidgets.QWidget()
            kl = QtWidgets.QHBoxLayout(kind_wrap)
            kl.setContentsMargins(6, 4, 6, 4)
            kind_tone = {"manual": "purple", "restore": "amber"}.get(item["kind"], "muted")
            kl.addWidget(StatusPill(item["kind"].upper(), kind_tone))
            self.table.setCellWidget(row, 2, kind_wrap)

            self.table.setItem(row, 3, QtWidgets.QTableWidgetItem(_fmt_size(item["size"])))

            act_w = QtWidgets.QWidget()
            act_l = QtWidgets.QHBoxLayout(act_w)
            act_l.setContentsMargins(6, 4, 6, 4)
            act_l.setSpacing(8)
            btn_rst = QtWidgets.QPushButton(tr(lang, "saves_restore"))
            btn_rst.setObjectName("tableBtn")
            btn_del = QtWidgets.QPushButton(tr(lang, "btn_delete"))
            btn_del.setObjectName("tableDangerBtn")
            make_pointing_cursor(btn_rst)
            make_pointing_cursor(btn_del)
            btn_rst.clicked.connect(lambda _=False, p=item["path"]: self._restore(p))
            btn_del.clicked.connect(lambda _=False, p=item["path"]: self._delete(p))
            act_l.addWidget(btn_rst)
            act_l.addWidget(btn_del)
            act_l.addStretch(1)
            self.table.setCellWidget(row, 4, act_w)

    def _sync(self, direction: str) -> None:
        cfg = self.get_cfg()
        emu_filter = self.cb_emu.currentData() or None
        shares = [s for s in cfg.get("shares", [])[:1] if s.get("sync_saves")]
        if not shares:
            return

        def _job(log):
            for s in shares:
                sync_saves_for_share(log, cfg, s, direction=direction, emulator_filter=emu_filter)
            save_cfg(cfg)

        self.run_async(tr(cfg.get("lang", "es"), "working"), _job, on_done=lambda _: self.refresh_table_async())

    def _manual_backup(self) -> None:
        cfg = self.get_cfg()
        emu_filter = self.cb_emu.currentData() or None
        nas_bdir = None
        for s in cfg.get("shares", [])[:1]:
            if s.get("sync_saves") and is_net_mounted(share_mountpoint(s)):
                nas_bdir = _saves_nas_backups_dir(s)
                break

        def _job(_log):
            local_saves = detect_saves_path(cfg)
            create_saves_backup(
                local_saves,
                nas_backups_root=nas_bdir,
                reason="manual",
                emulator_filter=emu_filter,
                cfg=cfg,
            )

        self.run_async(tr(cfg.get("lang", "es"), "working"), _job, on_done=lambda _: self.refresh_table_async())

    def _restore(self, path: str) -> None:
        cfg = self.get_cfg()
        self.run_async(
            tr(cfg.get("lang", "es"), "working"),
            lambda log: restore_saves_backup(log, cfg, path),
            on_done=lambda _: self.refresh_table_async(),
        )

    def _delete(self, path: str) -> None:
        delete_saves_backup(self.get_cfg(), path)
        self.refresh_table_async()
