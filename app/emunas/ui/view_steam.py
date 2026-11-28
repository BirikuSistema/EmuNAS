"""View 3: Smart Steam Library with Poster Grid, API Key Dialog, and Existing/Custom Steam Collections."""
from pathlib import Path
from typing import Callable

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PyQt6 import QtCore, QtGui, QtWidgets

from ..config import save_cfg
from ..i18n import tr
from ..models import GameEntry
from ..services.artwork import fetch_artwork_for_game, scan_games
from ..services.steam_vdf import (
    find_steam_userdata_configs,
    list_steam_collections,
    resolve_game_collection,
    sync_games_to_steam,
)
from .widgets import ActionCard, StatusPill, make_pointing_cursor


class SteamGridApiKeyDialog(QtWidgets.QDialog):
    """Clean dialog for entering the SteamGridDB Bearer API Token."""

    def __init__(self, lang: str, current_key: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr(lang, "steam_api_dialog_title"))
        self.setMinimumWidth(420)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        lay.addWidget(QtWidgets.QLabel(tr(lang, "steam_api_label")))
        self.ed_key = QtWidgets.QLineEdit(current_key)
        self.ed_key.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.ed_key.setPlaceholderText("SteamGridDB Bearer Token")
        lay.addWidget(self.ed_key)

        btns = QtWidgets.QHBoxLayout()
        btns.addStretch(1)
        btn_cancel = QtWidgets.QPushButton(tr(lang, "btn_cancel"))
        btn_save = QtWidgets.QPushButton(tr(lang, "btn_save"))
        btn_save.setObjectName("primaryBtn")
        make_pointing_cursor(btn_cancel)
        make_pointing_cursor(btn_save)
        btn_cancel.clicked.connect(self.reject)
        btn_save.clicked.connect(self.accept)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_save)
        lay.addLayout(btns)


class GamePosterCard(QtWidgets.QFrame):
    """Vertical 2:3 poster card with inclusion toggle and clickable Steam collection pill."""

    def __init__(
        self,
        game: GameEntry,
        display_collection: str,
        use_collections: bool,
        steam_collections: list[dict],
        lang: str,
        on_toggle: Callable[[GameEntry, bool], None],
        on_collection_pick: Callable[[GameEntry, str], None],
        parent=None,
    ):
        super().__init__(parent)
        self.game = game
        self.setObjectName("actionCard")
        self.setFixedSize(166, 294)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)

        poster = QtWidgets.QLabel()
        poster.setFixedSize(146, 206)
        poster.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        if game.grid_p and Path(game.grid_p).is_file():
            pm = QtGui.QPixmap(game.grid_p)
            if not pm.isNull():
                poster.setPixmap(
                    pm.scaled(
                        146,
                        206,
                        QtCore.Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                        QtCore.Qt.TransformationMode.SmoothTransformation,
                    )
                )
                poster.setStyleSheet("border-radius: 7px; background-color: #0b101b;")
            else:
                self._set_placeholder(poster, game)
        else:
            self._set_placeholder(poster, game)
        lay.addWidget(poster)

        row = QtWidgets.QHBoxLayout()
        row.setSpacing(6)
        chk = QtWidgets.QCheckBox()
        chk.setChecked(game.included)
        make_pointing_cursor(chk)
        chk.stateChanged.connect(lambda state: on_toggle(game, state == QtCore.Qt.CheckState.Checked.value))

        title_lbl = QtWidgets.QLabel(game.title)
        title_lbl.setToolTip(game.title)
        title_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #f1f5f9;")
        title_lbl.setWordWrap(False)
        metrics = QtGui.QFontMetrics(title_lbl.font())
        title_lbl.setText(metrics.elidedText(game.title, QtCore.Qt.TextElideMode.ElideRight, 114))

        row.addWidget(chk)
        row.addWidget(title_lbl, 1)
        lay.addLayout(row)

        col_label = display_collection if (use_collections and display_collection) else tr(lang, "steam_col_none")
        if game.desktop_input:
            col_label = f"🖥 {col_label}"
        else:
            col_label = f"📁 {col_label}"
        btn_col = QtWidgets.QPushButton(f"{col_label} ▾")
        btn_col.setEnabled(use_collections)
        btn_col.setToolTip(col_label)
        btn_col.setStyleSheet(
            "QPushButton { background-color: rgba(59, 130, 246, 0.14); color: #93c5fd; "
            "border: 1px solid rgba(59, 130, 246, 0.32); border-radius: 7px; "
            "padding: 3px 8px; font-size: 11px; font-weight: 600; min-height: 18px; }"
            "QPushButton:hover { background-color: rgba(59, 130, 246, 0.26); border-color: #3b82f6; }"
            "QPushButton:disabled { color: #64748b; background-color: #0d1320; border-color: #1b2538; }"
        )
        make_pointing_cursor(btn_col)
        btn_col.clicked.connect(
            lambda: self._open_collection_menu(btn_col, game, steam_collections, lang, on_collection_pick)
        )
        lay.addWidget(btn_col)

    @staticmethod
    def _open_collection_menu(
        anchor: QtWidgets.QWidget,
        game: GameEntry,
        steam_collections: list[dict],
        lang: str,
        on_pick: Callable[[GameEntry, str], None],
    ) -> None:
        menu = QtWidgets.QMenu(anchor)
        act_sys = menu.addAction(f"✨ {game.system}")
        act_sys.triggered.connect(lambda: on_pick(game, game.system))

        if steam_collections:
            menu.addSeparator()
            seen_names = {game.system.lower()}
            for col in steam_collections:
                cname = col["name"]
                if cname.lower() in seen_names:
                    continue
                seen_names.add(cname.lower())
                act = menu.addAction(f"📂 {cname} ({len(col.get('added', []))})")
                act.triggered.connect(lambda _=False, n=cname: on_pick(game, n))

        menu.addSeparator()
        act_custom = menu.addAction(tr(lang, "steam_col_custom_action"))
        act_custom.triggered.connect(lambda: _prompt_custom_collection(anchor, game, lang, on_pick))

        act_none = menu.addAction(tr(lang, "steam_col_none"))
        act_none.triggered.connect(lambda: on_pick(game, "__none__"))
        menu.exec(anchor.mapToGlobal(QtCore.QPoint(0, anchor.height())))

    @staticmethod
    def _set_placeholder(lbl: QtWidgets.QLabel, game: GameEntry) -> None:
        initials = "".join(w[0].upper() for w in game.title.split()[:2]) or "?"
        lbl.setText(f"{initials}\n\n{game.system}")
        lbl.setWordWrap(True)
        lbl.setStyleSheet(
            "background-color: #0d1320; border: 1px dashed #24324d; border-radius: 7px; "
            "color: #64748b; font-size: 13px; font-weight: 700; padding: 8px;"
        )


def _prompt_custom_collection(
    parent: QtWidgets.QWidget,
    game: GameEntry,
    lang: str,
    on_pick: Callable[[GameEntry, str], None],
) -> None:
    name, ok = QtWidgets.QInputDialog.getText(
        parent,
        tr(lang, "steam_collection_label"),
        game.title,
        text=game.system,
    )
    if ok and name.strip():
        on_pick(game, name.strip())


class SteamView(QtWidgets.QWidget):
    """View 3: Poster Grid with SteamGridDB API modal and existing/custom Steam collection management."""

    def __init__(self, get_cfg: Callable[[], dict], run_async: Callable, parent=None):
        super().__init__(parent)
        self.get_cfg = get_cfg
        self.run_async = run_async
        self._games: list[GameEntry] = []
        self._steam_collections: list[dict] = []

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(26, 22, 26, 22)
        lay.setSpacing(14)

        # Clean 1-line header
        hdr = QtWidgets.QHBoxLayout()
        hdr.setSpacing(8)
        self.lbl_title = QtWidgets.QLabel()
        self.lbl_title.setObjectName("viewTitle")
        self.pill_count = StatusPill("", "blue")
        hdr.addWidget(self.lbl_title)
        hdr.addWidget(self.pill_count)
        hdr.addStretch(1)

        self.btn_api = QtWidgets.QPushButton()
        self.btn_scan = QtWidgets.QPushButton()
        self.btn_art = QtWidgets.QPushButton()
        self.btn_sync = QtWidgets.QPushButton()
        self.btn_sync.setObjectName("primaryBtn")
        for b in (self.btn_api, self.btn_scan, self.btn_art, self.btn_sync):
            make_pointing_cursor(b)
        self.btn_api.clicked.connect(self._on_edit_api_key)
        self.btn_scan.clicked.connect(self._on_scan)
        self.btn_art.clicked.connect(self._on_fetch_art)
        self.btn_sync.clicked.connect(self._on_sync_steam)

        hdr.addWidget(self.btn_api)
        hdr.addWidget(self.btn_scan)
        hdr.addWidget(self.btn_art)
        hdr.addWidget(self.btn_sync)
        lay.addLayout(hdr)

        # Compact filter + Smart Collections Bar
        bar = ActionCard()
        bl_wrap = QtWidgets.QVBoxLayout(bar)
        bl_wrap.setContentsMargins(14, 10, 14, 10)
        bl_wrap.setSpacing(8)

        bl = QtWidgets.QHBoxLayout()
        bl.setSpacing(10)

        self.cb_sys = QtWidgets.QComboBox()
        self.cb_sys.setMinimumWidth(185)
        self.cb_sys.currentIndexChanged.connect(self._on_sys_filter_changed)
        bl.addWidget(self.cb_sys)

        self.chk_collections = QtWidgets.QCheckBox()
        self.chk_collections.setChecked(bool(self.get_cfg().get("steam", {}).get("use_collections", True)))
        make_pointing_cursor(self.chk_collections)
        self.chk_collections.toggled.connect(self._save_collections_pref)
        bl.addWidget(self.chk_collections)

        self.cb_collection = QtWidgets.QComboBox()
        self.cb_collection.setEditable(True)
        self.cb_collection.setMinimumWidth(220)
        bl.addWidget(self.cb_collection, 1)

        self.btn_apply_col = QtWidgets.QPushButton()
        make_pointing_cursor(self.btn_apply_col)
        self.btn_apply_col.clicked.connect(self._on_apply_collection_filter)
        bl.addWidget(self.btn_apply_col)
        bl_wrap.addLayout(bl)

        self.chk_include_emus = QtWidgets.QCheckBox()
        self.chk_include_emus.setChecked(bool(self.get_cfg().get("steam", {}).get("include_emulators", True)))
        make_pointing_cursor(self.chk_include_emus)
        self.chk_include_emus.toggled.connect(self._save_include_emus_pref)
        bl_wrap.addWidget(self.chk_include_emus)
        lay.addWidget(bar)

        # Poster Grid Scroll Area
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.grid_host = QtWidgets.QWidget()
        self.grid_lay = QtWidgets.QGridLayout(self.grid_host)
        self.grid_lay.setContentsMargins(0, 0, 0, 0)
        self.grid_lay.setSpacing(12)
        self.grid_lay.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignLeft)
        self.scroll.setWidget(self.grid_host)
        lay.addWidget(self.scroll, 1)

        self.retranslate()

    def on_activated(self) -> None:
        self._reload_steam_collections()
        self._refresh_collection_combo()
        self._render_grid()

    def _reload_steam_collections(self) -> None:
        self._steam_collections = list_steam_collections()

    def _refresh_api_button(self) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        has_key = bool(cfg.get("steam", {}).get("api_key", "").strip())
        self.btn_api.setText(tr(lang, "steam_api_btn_ok" if has_key else "steam_api_btn"))

    def _refresh_count_pill(self) -> None:
        lang = self.get_cfg().get("lang", "es")
        inc = sum(1 for g in self._games if g.included)
        self.pill_count.set_tone("blue" if inc else "muted", tr(lang, "steam_included_count", n=inc))

    def _refresh_collection_combo(self) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        flt = self.cb_sys.currentData() or ""
        use_cols = self.chk_collections.isChecked()
        self.cb_collection.setEnabled(use_cols)
        self.btn_apply_col.setEnabled(use_cols)

        self.cb_collection.blockSignals(True)
        self.cb_collection.clear()
        if flt:
            suggested = cfg.get("steam", {}).get("console_collections", {}).get(flt) or flt
            self.cb_collection.addItem(f"✨ {suggested}", suggested)
        else:
            self.cb_collection.addItem(tr(lang, "steam_col_auto"), "__auto__")

        seen = {flt.lower()} if flt else set()
        for col in self._steam_collections:
            cname = col["name"]
            if cname.lower() in seen:
                continue
            seen.add(cname.lower())
            self.cb_collection.addItem(f"📂 {cname} ({len(col.get('added', []))})", cname)

        self.cb_collection.addItem(tr(lang, "steam_col_none"), "__none__")
        self.cb_collection.blockSignals(False)

    def retranslate(self) -> None:
        lang = self.get_cfg().get("lang", "es")
        self.lbl_title.setText(tr(lang, "steam_title"))
        self._refresh_api_button()
        self._refresh_count_pill()
        self.btn_scan.setText(tr(lang, "steam_scan_btn"))
        self.btn_art.setText(tr(lang, "steam_fetch_art"))
        self.btn_sync.setText(tr(lang, "steam_sync_btn"))
        self.chk_collections.setText(tr(lang, "steam_collection_label"))
        self.chk_include_emus.setText(tr(lang, "steam_include_emus"))
        self.btn_apply_col.setText(tr(lang, "btn_apply"))
        self._refresh_sys_filter()
        self._refresh_collection_combo()
        self._render_grid()

    def _on_edit_api_key(self) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        cur_key = cfg.get("steam", {}).get("api_key", "")
        dlg = SteamGridApiKeyDialog(lang, cur_key, self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            cfg.setdefault("steam", {})["api_key"] = dlg.ed_key.text().strip()
            save_cfg(cfg)
            self._refresh_api_button()

    def _save_collections_pref(self, checked: bool) -> None:
        cfg = self.get_cfg()
        cfg.setdefault("steam", {})["use_collections"] = checked
        save_cfg(cfg)
        self._refresh_collection_combo()
        self._render_grid()

    def _save_include_emus_pref(self, checked: bool) -> None:
        cfg = self.get_cfg()
        cfg.setdefault("steam", {})["include_emulators"] = checked
        save_cfg(cfg)
        if self._games:
            self._on_scan()

    def _refresh_sys_filter(self) -> None:
        lang = self.get_cfg().get("lang", "es")
        cur = self.cb_sys.currentData()
        self.cb_sys.blockSignals(True)
        self.cb_sys.clear()
        self.cb_sys.addItem(tr(lang, "steam_filter_all"), "")
        counts: dict[str, int] = {}
        for g in self._games:
            counts[g.system] = counts.get(g.system, 0) + 1
        for s in sorted(counts):
            self.cb_sys.addItem(f"{s} ({counts[s]})", s)
        if cur:
            idx = self.cb_sys.findData(cur)
            if idx >= 0:
                self.cb_sys.setCurrentIndex(idx)
        self.cb_sys.blockSignals(False)

    def _on_sys_filter_changed(self) -> None:
        self._refresh_collection_combo()
        self._render_grid()

    def _selected_collection_value(self) -> str:
        txt = self.cb_collection.currentText().strip()
        idx = self.cb_collection.currentIndex()
        if idx >= 0 and txt == self.cb_collection.itemText(idx):
            return str(self.cb_collection.itemData(idx) or "")
        return txt

    def _on_apply_collection_filter(self) -> None:
        cfg = self.get_cfg()
        steam_cfg = cfg.setdefault("steam", {})
        c_cols = steam_cfg.setdefault("console_collections", {})
        g_cols = steam_cfg.setdefault("game_collections", {})

        val = self._selected_collection_value()
        flt = self.cb_sys.currentData() or ""

        if val == "__auto__":
            if flt:
                c_cols.pop(flt, None)
            else:
                c_cols.clear()
            for g in self._games:
                if not flt or g.system == flt:
                    g_cols.pop(g.id, None)
                    g.collection = g.system
        else:
            if flt:
                c_cols[flt] = val
                for g in self._games:
                    if g.system == flt:
                        g_cols.pop(g.id, None)
                        g.collection = "" if val == "__none__" else val
            else:
                for g in self._games:
                    g_cols[g.id] = val
                    g.collection = "" if val == "__none__" else val

        save_cfg(cfg)
        self._render_grid()

    def _on_game_collection_picked(self, game: GameEntry, col_name: str) -> None:
        cfg = self.get_cfg()
        steam_cfg = cfg.setdefault("steam", {})
        g_cols = steam_cfg.setdefault("game_collections", {})
        c_cols = steam_cfg.get("console_collections", {})
        default_for_sys = c_cols.get(game.system, game.system)
        if col_name == default_for_sys:
            g_cols.pop(game.id, None)
        else:
            g_cols[game.id] = col_name
        game.collection = "" if col_name == "__none__" else col_name
        save_cfg(cfg)
        self._render_grid()

    def _render_grid(self) -> None:
        while self.grid_lay.count():
            item = self.grid_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        self._refresh_count_pill()
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        use_cols = bool(cfg.get("steam", {}).get("use_collections", True))
        flt = self.cb_sys.currentData() or ""
        visible = [g for g in self._games if not flt or g.system == flt]
        if not visible:
            empty = QtWidgets.QLabel(tr(lang, "steam_empty"))
            empty.setStyleSheet("color: #64748b; padding: 36px;")
            self.grid_lay.addWidget(empty, 0, 0)
            return

        cols = max(2, (self.width() - 64) // 178) if self.width() > 300 else 4
        for idx, g in enumerate(visible):
            resolved = resolve_game_collection(g, cfg, use_collections=use_cols)
            card = GamePosterCard(
                g,
                resolved,
                use_cols,
                self._steam_collections,
                lang,
                self._toggle_game,
                self._on_game_collection_picked,
            )
            self.grid_lay.addWidget(card, idx // cols, idx % cols)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._games:
            self._render_grid()

    def _toggle_game(self, game: GameEntry, included: bool) -> None:
        game.included = included
        cfg = self.get_cfg()
        excl = set(cfg.setdefault("steam", {}).get("excluded_games", []))
        if included:
            excl.discard(game.id)
        else:
            excl.add(game.id)
        cfg["steam"]["excluded_games"] = sorted(excl)
        save_cfg(cfg)
        self._refresh_count_pill()

    def _on_scan(self) -> None:
        cfg = self.get_cfg()
        self._reload_steam_collections()

        def _job(_log):
            return scan_games(cfg)

        def _done(res: list[GameEntry]):
            self._games = res
            self._refresh_sys_filter()
            self._refresh_collection_combo()
            self._render_grid()

        self.run_async(tr(cfg.get("lang", "es"), "steam_scan_btn"), _job, on_done=_done)

    def _on_fetch_art(self) -> None:
        cfg = self.get_cfg()
        api_key = cfg.get("steam", {}).get("api_key", "").strip()
        if not api_key:
            self._on_edit_api_key()
            api_key = cfg.get("steam", {}).get("api_key", "").strip()
        if not api_key or not self._games:
            return

        def _job(log):
            for g in self._games:
                if g.included:
                    log(g.title)
                    fetch_artwork_for_game(g, api_key, cfg)

        self.run_async(tr(cfg.get("lang", "es"), "steam_fetch_art"), _job, on_done=lambda _: self._render_grid())

    def _on_sync_steam(self) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        use_cols = self.chk_collections.isChecked()
        accounts = find_steam_userdata_configs()
        if not accounts:
            QtWidgets.QMessageBox.warning(self, "EmuNAS", tr(lang, "steam_no_account"))
            return

        def _job(log):
            total = 0
            for acc_cfg in accounts:
                res = sync_games_to_steam(
                    log,
                    self._games,
                    acc_cfg,
                    close_steam=True,
                    use_collections=use_cols,
                    cfg=cfg,
                )
                total = res["synced"]
            return total

        def _done(cnt: int):
            self._reload_steam_collections()
            self._refresh_collection_combo()
            QtWidgets.QMessageBox.information(
                self, "EmuNAS", tr(lang, "steam_sync_ok", count=cnt, user=accounts[0].parent.name)
            )

        self.run_async(tr(lang, "steam_sync_btn"), _job, on_done=_done)
