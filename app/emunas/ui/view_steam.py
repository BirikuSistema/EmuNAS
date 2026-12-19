"""View 3: Smart Steam Library with Persistent Cache, Multi-Select Collections, Removal & API Key Persistence."""
from pathlib import Path
from typing import Callable, Optional

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PyQt6 import QtCore, QtGui, QtWidgets

from ..config import get_steamgriddb_api_key, save_cfg, set_steamgriddb_api_key
from ..i18n import tr
from ..models import GameEntry
from ..services.artwork import fetch_artwork_for_game, load_cached_games, save_cached_games, scan_games
from ..services.steam_vdf import (
    compute_steam_appid,
    find_steam_userdata_configs,
    get_synced_steam_appids,
    list_steam_collections,
    prepare_steam_for_write,
    relaunch_steam_silent,
    remove_games_from_steam,
    resolve_game_collection,
    sync_games_to_steam,
)
from .widgets import ActionCard, StatusPill, make_pointing_cursor


class SteamGridApiKeyDialog(QtWidgets.QDialog):
    """Dialog for entering, viewing, or explicitly clearing the SteamGridDB Bearer API Token."""

    def __init__(self, lang: str, current_key: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr(lang, "steam_api_dialog_title"))
        self.setMinimumWidth(460)
        self.clear_requested = False

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        lbl = QtWidgets.QLabel(tr(lang, "steam_api_label"))
        lbl.setWordWrap(True)
        lay.addWidget(lbl)

        key_row = QtWidgets.QHBoxLayout()
        self.ed_key = QtWidgets.QLineEdit(current_key)
        self.ed_key.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.ed_key.setPlaceholderText("SteamGridDB Bearer Token")
        btn_eye = QtWidgets.QPushButton("👁")
        btn_eye.setFixedWidth(36)
        btn_eye.setCheckable(True)
        make_pointing_cursor(btn_eye)
        btn_eye.toggled.connect(
            lambda checked: self.ed_key.setEchoMode(
                QtWidgets.QLineEdit.EchoMode.Normal if checked else QtWidgets.QLineEdit.EchoMode.Password
            )
        )
        key_row.addWidget(self.ed_key, 1)
        key_row.addWidget(btn_eye)
        lay.addLayout(key_row)

        btns = QtWidgets.QHBoxLayout()
        if current_key:
            btn_clear = QtWidgets.QPushButton(tr(lang, "steam_api_clear"))
            btn_clear.setObjectName("dangerBtn")
            make_pointing_cursor(btn_clear)
            btn_clear.clicked.connect(self._clear_key)
            btns.addWidget(btn_clear)
        btns.addStretch(1)
        btn_cancel = QtWidgets.QPushButton(tr(lang, "btn_cancel"))
        btn_save = QtWidgets.QPushButton(tr(lang, "btn_save"))
        btn_save.setObjectName("primaryBtn")
        make_pointing_cursor(btn_cancel)
        make_pointing_cursor(btn_save)
        btn_cancel.clicked.connect(self.reject)
        btn_save.clicked.connect(self._save_key)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_save)
        lay.addLayout(btns)

    def _clear_key(self) -> None:
        self.clear_requested = True
        self.ed_key.setText("")
        self.accept()

    def _save_key(self) -> None:
        # Guard against accidentally wiping an existing saved token with blank input
        if not self.ed_key.text().strip():
            self.reject()
            return
        self.accept()


class GamePosterCard(QtWidgets.QFrame):
    """Vertical 2:3 poster card with click-to-select, inclusion toggle, Steam badge, and collection/remove menu."""

    def __init__(
        self,
        game: GameEntry,
        display_collection: str,
        use_collections: bool,
        steam_collections: list[str],
        in_steam: bool,
        selected: bool,
        lang: str,
        on_toggle: Callable[[GameEntry, bool], None],
        on_select_toggle: Callable[[GameEntry], None],
        on_collection_pick: Callable[[GameEntry, str], None],
        on_remove_from_steam: Callable[[GameEntry], None],
        poster_pixmap: Optional["QtGui.QPixmap"] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.game = game
        self._on_select_toggle = on_select_toggle
        self.setObjectName("actionCard")
        self.setFixedSize(166, 304)
        self._selected = selected
        self._apply_card_border()

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)

        poster_wrap = QtWidgets.QWidget()
        poster_wrap.setFixedSize(146, 206)
        poster = QtWidgets.QLabel(poster_wrap)
        poster.setGeometry(0, 0, 146, 206)
        poster.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        if poster_pixmap is not None and not poster_pixmap.isNull():
            poster.setPixmap(poster_pixmap)
            poster.setStyleSheet("border-radius: 7px; background-color: #0b101b;")
        else:
            self._set_placeholder(poster, game)

        if in_steam:
            badge = QtWidgets.QLabel(tr(lang, "steam_in_steam_badge"), poster_wrap)
            badge.setStyleSheet(
                "background-color: rgba(22, 163, 74, 0.90); color: #ffffff; "
                "border-radius: 6px; padding: 2px 6px; font-size: 10px; font-weight: 700;"
            )
            badge.adjustSize()
            badge.move(6, 6)

        self._sel_dot = QtWidgets.QLabel("✓", poster_wrap)
        self._sel_dot.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self._sel_dot.setFixedSize(22, 22)
        self._sel_dot.setStyleSheet(
            "background-color: #3b82f6; color: #ffffff; border: 2px solid #93c5fd; "
            "border-radius: 11px; font-size: 12px; font-weight: 700;"
        )
        self._sel_dot.move(146 - 28, 6)
        self._sel_dot.setVisible(selected)

        make_pointing_cursor(poster_wrap)
        lay.addWidget(poster_wrap)

        row = QtWidgets.QHBoxLayout()
        row.setSpacing(6)
        self._chk = QtWidgets.QCheckBox()
        self._chk.setChecked(game.included)
        make_pointing_cursor(self._chk)
        self._chk.stateChanged.connect(lambda state: on_toggle(game, state == QtCore.Qt.CheckState.Checked.value))

        title_lbl = QtWidgets.QLabel(game.title)
        title_lbl.setToolTip(game.title)
        title_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #f1f5f9;")
        title_lbl.setWordWrap(False)
        metrics = QtGui.QFontMetrics(title_lbl.font())
        title_lbl.setText(metrics.elidedText(game.title, QtCore.Qt.TextElideMode.ElideRight, 114))

        row.addWidget(self._chk)
        row.addWidget(title_lbl, 1)
        lay.addLayout(row)

        col_label = display_collection if (use_collections and display_collection) else tr(lang, "steam_col_none")
        prefix = "🖥 " if game.desktop_input else "📁 "
        btn_text = f"{prefix}{col_label}"
        btn_col = QtWidgets.QPushButton(f"{btn_text} ▾")
        btn_col.setToolTip(col_label)
        btn_col.setStyleSheet(
            "QPushButton { background-color: rgba(59, 130, 246, 0.14); color: #93c5fd; "
            "border: 1px solid rgba(59, 130, 246, 0.32); border-radius: 7px; "
            "padding: 3px 8px; font-size: 11px; font-weight: 600; min-height: 18px; }"
            "QPushButton:hover { background-color: rgba(59, 130, 246, 0.26); border-color: #3b82f6; }"
        )
        make_pointing_cursor(btn_col)
        btn_col.clicked.connect(
            lambda: self._open_card_menu(
                btn_col,
                game,
                use_collections,
                steam_collections,
                in_steam,
                lang,
                on_collection_pick,
                on_remove_from_steam,
            )
        )
        lay.addWidget(btn_col)

    def set_selected(self, selected: bool) -> None:
        if self._selected == selected:
            return
        self._selected = selected
        self._sel_dot.setVisible(selected)
        self._apply_card_border()

    def set_included(self, included: bool) -> None:
        if self._chk.isChecked() != included:
            self._chk.blockSignals(True)
            self._chk.setChecked(included)
            self._chk.blockSignals(False)

    def _apply_card_border(self) -> None:
        if self._selected:
            self.setStyleSheet(
                "QFrame#actionCard { background-color: #16233d; border: 2px solid #3b82f6; border-radius: 12px; }"
            )
        else:
            self.setStyleSheet("")

    def mousePressEvent(self, event) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._on_select_toggle(self.game)
            return
        super().mousePressEvent(event)

    @staticmethod
    def _open_card_menu(
        anchor: QtWidgets.QWidget,
        game: GameEntry,
        use_collections: bool,
        collection_names: list[str],
        in_steam: bool,
        lang: str,
        on_pick: Callable[[GameEntry, str], None],
        on_remove: Callable[[GameEntry], None],
    ) -> None:
        menu = QtWidgets.QMenu(anchor)
        if use_collections:
            act_sys = menu.addAction(f"✨ {game.system}")
            act_sys.triggered.connect(lambda: on_pick(game, game.system))

            if collection_names:
                menu.addSeparator()
                seen_names = {game.system.lower()}
                for cname in collection_names:
                    if cname.lower() in seen_names:
                        continue
                    seen_names.add(cname.lower())
                    act = menu.addAction(f"📂 {cname}")
                    act.triggered.connect(lambda _=False, n=cname: on_pick(game, n))

            menu.addSeparator()
            act_custom = menu.addAction(tr(lang, "steam_col_custom_action"))
            act_custom.triggered.connect(lambda: _prompt_custom_collection(anchor, game, lang, on_pick))

            act_none = menu.addAction(tr(lang, "steam_col_none"))
            act_none.triggered.connect(lambda: on_pick(game, "__none__"))

        if in_steam:
            if use_collections:
                menu.addSeparator()
            act_rem = menu.addAction(tr(lang, "steam_remove_btn"))
            act_rem.triggered.connect(lambda: on_remove(game))

        if menu.actions():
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
    """View 3: Persistent Poster Grid with Multi-Select Collections, Steam Removal, and API Key Sync."""

    def __init__(self, get_cfg: Callable[[], dict], run_async: Callable, parent=None):
        super().__init__(parent)
        self.get_cfg = get_cfg
        self.run_async = run_async
        self._games: list[GameEntry] = []
        self._selected_ids: set[str] = set()
        self._synced_appids: set[int] = set()
        self._steam_collections: list[dict] = []
        self._cards_by_id: dict[str, GamePosterCard] = {}
        self._poster_cache: dict[str, QtGui.QPixmap] = {}
        self._last_cols = 0
        self._loaded_cache = False

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(26, 22, 26, 22)
        lay.setSpacing(14)

        # Clean 1-line header
        hdr = QtWidgets.QHBoxLayout()
        hdr.setSpacing(8)
        self.lbl_title = QtWidgets.QLabel()
        self.lbl_title.setObjectName("viewTitle")
        self.pill_count = StatusPill("", "blue")
        self.pill_last_sync = StatusPill("", "muted")
        hdr.addWidget(self.lbl_title)
        hdr.addWidget(self.pill_count)
        hdr.addWidget(self.pill_last_sync)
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

        # Compact filter + Smart Collections + Bulk Actions Bar
        bar = ActionCard()
        bl_wrap = QtWidgets.QVBoxLayout(bar)
        bl_wrap.setContentsMargins(14, 10, 14, 10)
        bl_wrap.setSpacing(8)

        # Row 1: Filter + Collections assignment
        bl = QtWidgets.QHBoxLayout()
        bl.setSpacing(10)

        self.cb_sys = QtWidgets.QComboBox()
        self.cb_sys.setMinimumWidth(175)
        self.cb_sys.currentIndexChanged.connect(self._on_sys_filter_changed)
        bl.addWidget(self.cb_sys)

        self.chk_collections = QtWidgets.QCheckBox()
        self.chk_collections.setChecked(bool(self.get_cfg().get("steam", {}).get("use_collections", True)))
        make_pointing_cursor(self.chk_collections)
        self.chk_collections.toggled.connect(self._save_collections_pref)
        bl.addWidget(self.chk_collections)

        self.cb_collection = QtWidgets.QComboBox()
        self.cb_collection.setEditable(False)
        self.cb_collection.setMinimumWidth(210)
        self.cb_collection.activated.connect(self._on_collection_combo_activated)
        make_pointing_cursor(self.cb_collection)
        bl.addWidget(self.cb_collection, 1)

        self.btn_new_col = QtWidgets.QPushButton("+")
        self.btn_new_col.setFixedWidth(34)
        make_pointing_cursor(self.btn_new_col)
        self.btn_new_col.clicked.connect(self._prompt_new_top_collection)
        bl.addWidget(self.btn_new_col)

        self.btn_apply_col = QtWidgets.QPushButton()
        make_pointing_cursor(self.btn_apply_col)
        self.btn_apply_col.clicked.connect(self._on_apply_collection_filter)
        bl.addWidget(self.btn_apply_col)
        bl_wrap.addLayout(bl)

        # Row 2: Include emulators + Selection & Steam Removal controls
        bl2 = QtWidgets.QHBoxLayout()
        bl2.setSpacing(8)

        self.chk_include_emus = QtWidgets.QCheckBox()
        self.chk_include_emus.setChecked(bool(self.get_cfg().get("steam", {}).get("include_emulators", True)))
        make_pointing_cursor(self.chk_include_emus)
        self.chk_include_emus.toggled.connect(self._save_include_emus_pref)
        bl2.addWidget(self.chk_include_emus)
        bl2.addStretch(1)

        self.pill_selected = StatusPill("", "muted")
        self.pill_selected.setVisible(False)
        bl2.addWidget(self.pill_selected)

        self.btn_sel_visible = QtWidgets.QPushButton()
        self.btn_sel_none = QtWidgets.QPushButton()
        self.btn_toggle_sel = QtWidgets.QPushButton()
        self.btn_remove_steam = QtWidgets.QPushButton()
        self.btn_remove_steam.setObjectName("dangerBtn")
        for b in (self.btn_sel_visible, self.btn_sel_none, self.btn_toggle_sel, self.btn_remove_steam):
            make_pointing_cursor(b)
        self.btn_sel_visible.clicked.connect(self._select_visible)
        self.btn_sel_none.clicked.connect(self._clear_selection)
        self.btn_toggle_sel.clicked.connect(self._toggle_selected_inclusion)
        self.btn_remove_steam.clicked.connect(self._on_remove_from_steam_bulk)

        bl2.addWidget(self.btn_sel_visible)
        bl2.addWidget(self.btn_sel_none)
        bl2.addWidget(self.btn_toggle_sel)
        bl2.addWidget(self.btn_remove_steam)
        bl_wrap.addLayout(bl2)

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
        cfg = self.get_cfg()
        if not self._loaded_cache:
            self._loaded_cache = True
            # Recover API key from local backup or shared NAS file if available
            get_steamgriddb_api_key(cfg, allow_nas=True)
            cached, _last_scan = load_cached_games(cfg)
            if cached:
                self._games = cached
        self._reload_steam_state()
        self._refresh_api_button()
        self._refresh_sys_filter()
        self._refresh_collection_combo()
        self._render_grid()

    def _reload_steam_state(self) -> None:
        self._steam_collections = list_steam_collections()
        self._synced_appids = get_synced_steam_appids()

    def _all_collection_names(self) -> list[str]:
        """Merges Steam cloud collections, VDF tags, saved custom/assigned collections, and detected systems."""
        cfg = self.get_cfg()
        steam_cfg = cfg.get("steam", {})
        names: list[str] = []
        seen: set[str] = set()

        def _add(raw: str) -> None:
            clean = str(raw or "").strip()
            if not clean or clean in ("__none__", "__auto__", "__new__"):
                return
            low = clean.lower()
            if low not in seen:
                seen.add(low)
                names.append(clean)

        for col in self._steam_collections:
            _add(col.get("name", ""))
        for val in (steam_cfg.get("custom_collections") or []):
            _add(val)
        for val in (steam_cfg.get("console_collections") or {}).values():
            _add(val)
        for val in (steam_cfg.get("game_collections") or {}).values():
            _add(val)
        for g in self._games:
            _add(g.system)
        names.sort(key=lambda s: s.lower())
        return names

    def _visible_games(self) -> list[GameEntry]:
        flt = self.cb_sys.currentData() or ""
        return [g for g in self._games if not flt or g.system == flt]

    def _target_games_for_bulk(self) -> list[GameEntry]:
        if self._selected_ids:
            return [g for g in self._games if g.id in self._selected_ids]
        return self._visible_games()

    def _refresh_api_button(self) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        has_key = bool(get_steamgriddb_api_key(cfg, allow_nas=True))
        self.btn_api.setText(tr(lang, "steam_api_btn_ok" if has_key else "steam_api_btn"))

    def _refresh_count_pill(self) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        inc = sum(1 for g in self._games if g.included)
        self.pill_count.set_tone("blue" if inc else "muted", tr(lang, "steam_included_count", n=inc))

        last_sync = str(cfg.get("steam", {}).get("last_sync") or "").strip()
        if last_sync:
            self.pill_last_sync.set_tone("green", tr(lang, "steam_last_sync", date=last_sync))
        else:
            self.pill_last_sync.set_tone("muted", tr(lang, "steam_never_synced"))

        sel_n = len(self._selected_ids)
        self.pill_selected.setVisible(sel_n > 0)
        if sel_n:
            self.pill_selected.set_tone("purple", tr(lang, "steam_selected_count", n=sel_n))
        target_n = len(self._target_games_for_bulk())
        self.btn_apply_col.setText(tr(lang, "steam_apply_selected", n=target_n))
        self.btn_toggle_sel.setText(tr(lang, "steam_toggle_include", n=sel_n))
        self.btn_toggle_sel.setEnabled(sel_n > 0)
        self.btn_sel_none.setEnabled(sel_n > 0)
        self.btn_sel_visible.setEnabled(bool(self._visible_games()))

    def _refresh_collection_combo(self, prefer_data: Optional[str] = None) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        flt = self.cb_sys.currentData() or ""
        use_cols = self.chk_collections.isChecked()
        self.cb_collection.setEnabled(use_cols)
        self.btn_new_col.setEnabled(use_cols)
        self.btn_apply_col.setEnabled(use_cols and bool(self._target_games_for_bulk()))

        self.cb_collection.blockSignals(True)
        prev_data = prefer_data if prefer_data is not None else self.cb_collection.currentData()
        self.cb_collection.clear()
        if flt and not self._selected_ids:
            suggested = cfg.get("steam", {}).get("console_collections", {}).get(flt) or flt
            if suggested not in ("__none__", "__auto__", "__new__"):
                self.cb_collection.addItem(f"✨ {suggested}", suggested)
            self.cb_collection.addItem(tr(lang, "steam_col_auto"), "__auto__")
        else:
            self.cb_collection.addItem(tr(lang, "steam_col_auto"), "__auto__")

        counts_by_name = {c["name"].lower(): len(c.get("added", [])) for c in self._steam_collections}
        seen = set()
        if flt and not self._selected_ids:
            suggested = cfg.get("steam", {}).get("console_collections", {}).get(flt) or flt
            seen.add(str(suggested).lower())
        for cname in self._all_collection_names():
            if cname.lower() in seen:
                continue
            seen.add(cname.lower())
            cnt = counts_by_name.get(cname.lower())
            label = f"📂 {cname} ({cnt})" if cnt is not None else f"📂 {cname}"
            self.cb_collection.addItem(label, cname)

        self.cb_collection.addItem(tr(lang, "steam_col_none"), "__none__")
        self.cb_collection.addItem(tr(lang, "steam_col_custom_action"), "__new__")

        if prev_data and prev_data != "__new__":
            idx = self.cb_collection.findData(prev_data)
            if idx >= 0:
                self.cb_collection.setCurrentIndex(idx)
        self.cb_collection.blockSignals(False)

    def _on_collection_combo_activated(self, index: int) -> None:
        if self.cb_collection.itemData(index) == "__new__":
            self._prompt_new_top_collection()

    def _prompt_new_top_collection(self) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        flt = self.cb_sys.currentData() or ""
        name, ok = QtWidgets.QInputDialog.getText(
            self,
            tr(lang, "steam_collection_label"),
            tr(lang, "steam_col_new_prompt"),
            text=flt,
        )
        clean = name.strip() if ok else ""
        if not clean:
            self._refresh_collection_combo(prefer_data="__auto__")
            return
        custom_list = cfg.setdefault("steam", {}).setdefault("custom_collections", [])
        if all(str(x).lower() != clean.lower() for x in custom_list):
            custom_list.append(clean)
            custom_list.sort(key=lambda s: s.lower())
            save_cfg(cfg)
        self._refresh_collection_combo(prefer_data=clean)

    def retranslate(self) -> None:
        lang = self.get_cfg().get("lang", "es")
        self.lbl_title.setText(tr(lang, "steam_title"))
        self._refresh_api_button()
        self.btn_scan.setText(tr(lang, "steam_scan_btn"))
        self.btn_art.setText(tr(lang, "steam_fetch_art"))
        self.btn_sync.setText(tr(lang, "steam_sync_btn"))
        self.chk_collections.setText(tr(lang, "steam_collection_label"))
        self.chk_include_emus.setText(tr(lang, "steam_include_emus"))
        self.btn_sel_visible.setText(tr(lang, "steam_select_visible"))
        self.btn_sel_none.setText(tr(lang, "steam_select_none"))
        self.btn_remove_steam.setText(tr(lang, "steam_remove_btn"))
        self.btn_new_col.setToolTip(tr(lang, "steam_col_new_btn_tip"))
        self._refresh_sys_filter()
        self._refresh_collection_combo()
        self._render_grid()

    def _on_edit_api_key(self) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        cur_key = get_steamgriddb_api_key(cfg, allow_nas=True)
        dlg = SteamGridApiKeyDialog(lang, cur_key, self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            if dlg.clear_requested:
                set_steamgriddb_api_key(cfg, "", sync_nas=True)
            else:
                set_steamgriddb_api_key(cfg, dlg.ed_key.text().strip(), sync_nas=True)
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
        if self.cb_collection.isEditable():
            txt = self.cb_collection.currentText().strip()
            idx = self.cb_collection.currentIndex()
            if idx >= 0 and txt == self.cb_collection.itemText(idx):
                return str(self.cb_collection.itemData(idx) or "")
            return txt
        data = self.cb_collection.currentData()
        return str(data or "")

    def _on_apply_collection_filter(self) -> None:
        cfg = self.get_cfg()
        steam_cfg = cfg.setdefault("steam", {})
        c_cols = steam_cfg.setdefault("console_collections", {})
        g_cols = steam_cfg.setdefault("game_collections", {})

        val = self._selected_collection_value()
        if not val or val == "__new__":
            self._prompt_new_top_collection()
            return
        flt = self.cb_sys.currentData() or ""

        if self._selected_ids:
            targets = [g for g in self._games if g.id in self._selected_ids]
            for g in targets:
                if val == "__auto__":
                    g_cols.pop(g.id, None)
                    g.collection = c_cols.get(g.system, g.system)
                else:
                    g_cols[g.id] = val
                    g.collection = "" if val == "__none__" else val
        elif val == "__auto__":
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
        save_cached_games(self._games)
        self._refresh_collection_combo()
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
        save_cached_games(self._games)
        self._refresh_collection_combo()
        self._render_grid()

    def _toggle_card_selection(self, game: GameEntry) -> None:
        if game.id in self._selected_ids:
            self._selected_ids.discard(game.id)
            selected = False
        else:
            self._selected_ids.add(game.id)
            selected = True
        card = self._cards_by_id.get(game.id)
        if card is not None:
            card.set_selected(selected)
        self._refresh_count_pill()
        self._refresh_collection_combo()

    def _select_visible(self) -> None:
        for g in self._visible_games():
            self._selected_ids.add(g.id)
            card = self._cards_by_id.get(g.id)
            if card is not None:
                card.set_selected(True)
        self._refresh_count_pill()
        self._refresh_collection_combo()

    def _clear_selection(self) -> None:
        prev_ids = list(self._selected_ids)
        self._selected_ids.clear()
        for gid in prev_ids:
            card = self._cards_by_id.get(gid)
            if card is not None:
                card.set_selected(False)
        self._refresh_count_pill()
        self._refresh_collection_combo()

    def _toggle_selected_inclusion(self) -> None:
        if not self._selected_ids:
            return
        cfg = self.get_cfg()
        excl = set(cfg.setdefault("steam", {}).get("excluded_games", []))
        targets = [g for g in self._games if g.id in self._selected_ids]
        # If any selected game is excluded, include all; otherwise exclude all
        new_state = any(not g.included for g in targets)
        for g in targets:
            g.included = new_state
            if new_state:
                excl.discard(g.id)
            else:
                excl.add(g.id)
            card = self._cards_by_id.get(g.id)
            if card is not None:
                card.set_included(new_state)
        cfg["steam"]["excluded_games"] = sorted(excl)
        save_cfg(cfg)
        save_cached_games(self._games)
        self._refresh_count_pill()

    def _get_poster_pixmap(self, path_str: str) -> Optional["QtGui.QPixmap"]:
        if not path_str:
            return None
        cached = self._poster_cache.get(path_str)
        if cached is not None:
            return cached
        p = Path(path_str)
        if not p.is_file():
            return None
        pm = QtGui.QPixmap(path_str)
        if pm.isNull():
            return None
        scaled = pm.scaled(
            146,
            206,
            QtCore.Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            QtCore.Qt.TransformationMode.SmoothTransformation,
        )
        self._poster_cache[path_str] = scaled
        return scaled

    def _is_game_in_steam(self, game: GameEntry) -> bool:
        aid = game.steam_appid or compute_steam_appid(f'"{game.launch_cmd}"', game.title)
        return aid in self._synced_appids

    def _render_grid(self) -> None:
        while self.grid_lay.count():
            item = self.grid_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._cards_by_id.clear()

        self._refresh_count_pill()
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        use_cols = bool(cfg.get("steam", {}).get("use_collections", True))
        self.btn_apply_col.setEnabled(use_cols and bool(self._target_games_for_bulk()))

        visible = self._visible_games()
        if not visible:
            empty = QtWidgets.QLabel(tr(lang, "steam_empty"))
            empty.setStyleSheet("color: #64748b; padding: 36px;")
            self.grid_lay.addWidget(empty, 0, 0)
            return

        cols = max(2, (self.width() - 64) // 178) if self.width() > 300 else 4
        self._last_cols = cols
        col_names = self._all_collection_names()
        for idx, g in enumerate(visible):
            resolved = resolve_game_collection(g, cfg, use_collections=use_cols)
            card = GamePosterCard(
                g,
                resolved,
                use_cols,
                col_names,
                self._is_game_in_steam(g),
                g.id in self._selected_ids,
                lang,
                self._toggle_game,
                self._toggle_card_selection,
                self._on_game_collection_picked,
                self._on_remove_single_game_from_steam,
                poster_pixmap=self._get_poster_pixmap(g.grid_p),
            )
            self._cards_by_id[g.id] = card
            self.grid_lay.addWidget(card, idx // cols, idx % cols)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._games:
            cols = max(2, (self.width() - 64) // 178) if self.width() > 300 else 4
            if cols != self._last_cols:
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
        self._reload_steam_state()

        def _job(_log):
            return scan_games(cfg)

        def _done(res: list[GameEntry]):
            self._games = res
            self._poster_cache.clear()
            valid_ids = {g.id for g in res}
            self._selected_ids &= valid_ids
            save_cached_games(res)
            self._refresh_sys_filter()
            self._refresh_collection_combo()
            self._render_grid()

        self.run_async(tr(cfg.get("lang", "es"), "steam_scan_btn"), _job, on_done=_done)

    def _on_fetch_art(self) -> None:
        cfg = self.get_cfg()
        api_key = get_steamgriddb_api_key(cfg, allow_nas=True)
        if not api_key:
            self._on_edit_api_key()
            api_key = get_steamgriddb_api_key(cfg, allow_nas=True)
        if not api_key or not self._games:
            return

        targets = [g for g in self._target_games_for_bulk() if g.included] if self._selected_ids else [
            g for g in self._games if g.included
        ]

        def _job(log):
            for g in targets:
                log(g.title)
                fetch_artwork_for_game(g, api_key, cfg)
                if g.grid_p:
                    self._poster_cache.pop(g.grid_p, None)
            save_cached_games(self._games)

        self.run_async(tr(cfg.get("lang", "es"), "steam_fetch_art"), _job, on_done=lambda _: self._render_grid())

    def _on_sync_steam(self) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        use_cols = self.chk_collections.isChecked()
        accounts = find_steam_userdata_configs()
        if not accounts:
            QtWidgets.QMessageBox.warning(self, "EmuNAS", tr(lang, "steam_no_account"))
            return

        # If the user explicitly selected cards and clicked Sync, ensure they are included
        if self._selected_ids:
            excl = set(cfg.setdefault("steam", {}).get("excluded_games", []))
            changed_incl = False
            for g in self._games:
                if g.id in self._selected_ids and not g.included:
                    g.included = True
                    excl.discard(g.id)
                    changed_incl = True
            if changed_incl:
                cfg["steam"]["excluded_games"] = sorted(excl)
                save_cfg(cfg)

        def _job(log):
            steam_state = prepare_steam_for_write(log, close_steam=True)
            total = 0
            for acc_cfg in accounts:
                res = sync_games_to_steam(
                    log,
                    self._games,
                    acc_cfg,
                    close_steam=False,
                    use_collections=use_cols,
                    cfg=cfg,
                    relaunch_steam=False,
                )
                total = res["synced"]
            restarted = False
            if steam_state["can_relaunch"] and steam_state["was_running"]:
                restarted = relaunch_steam_silent(log)
            save_cached_games(self._games)
            return {
                "count": total,
                "restart_required": steam_state["restart_required"],
                "restarted": restarted,
            }

        def _done(info: dict):
            self._reload_steam_state()
            self._refresh_collection_combo()
            self._render_grid()
            if info.get("restart_required"):
                key = "steam_sync_ok_restart"
            elif info.get("restarted"):
                key = "steam_sync_ok_restarted"
            else:
                key = "steam_sync_ok"
            QtWidgets.QMessageBox.information(
                self, "EmuNAS", tr(lang, key, count=info["count"], user=accounts[0].parent.name)
            )

        self.run_async(tr(lang, "steam_sync_btn"), _job, on_done=_done)

    def _execute_steam_removal(self, target_appids: set[int], remove_all_emunas: bool = False) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        accounts = find_steam_userdata_configs()
        if not accounts:
            QtWidgets.QMessageBox.warning(self, "EmuNAS", tr(lang, "steam_no_account"))
            return

        def _job(log):
            steam_state = prepare_steam_for_write(log, close_steam=True)
            removed = 0
            for acc_cfg in accounts:
                res = remove_games_from_steam(
                    log,
                    target_appids,
                    acc_cfg,
                    close_steam=False,
                    cfg=cfg,
                    remove_all_emunas=remove_all_emunas,
                    relaunch_steam=False,
                )
                removed = max(removed, res["removed"])
            restarted = False
            if steam_state["can_relaunch"] and steam_state["was_running"]:
                restarted = relaunch_steam_silent(log)
            return {
                "count": removed,
                "restart_required": steam_state["restart_required"],
                "restarted": restarted,
            }

        def _done(info: dict):
            self._selected_ids.clear()
            self._reload_steam_state()
            self._refresh_collection_combo()
            self._render_grid()
            if info.get("restart_required"):
                key = "steam_remove_ok_restart"
            elif info.get("restarted"):
                key = "steam_remove_ok_restarted"
            else:
                key = "steam_remove_ok"
            QtWidgets.QMessageBox.information(self, "EmuNAS", tr(lang, key, count=info["count"]))

        self.run_async(tr(lang, "steam_remove_btn"), _job, on_done=_done)

    def _on_remove_single_game_from_steam(self, game: GameEntry) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        msg = tr(lang, "steam_remove_confirm_one", title=game.title)
        if QtWidgets.QMessageBox.question(self, "EmuNAS", msg) != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        aid = game.steam_appid or compute_steam_appid(f'"{game.launch_cmd}"', game.title)
        # Also mark excluded so the next sync does not immediately re-add it
        excl = set(cfg.setdefault("steam", {}).get("excluded_games", []))
        excl.add(game.id)
        cfg["steam"]["excluded_games"] = sorted(excl)
        game.included = False
        save_cfg(cfg)
        save_cached_games(self._games)
        self._execute_steam_removal({aid}, remove_all_emunas=False)

    def _on_remove_from_steam_bulk(self) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        if self._selected_ids:
            targets = [g for g in self._games if g.id in self._selected_ids]
            msg = tr(lang, "steam_remove_confirm_many", n=len(targets))
            if QtWidgets.QMessageBox.question(self, "EmuNAS", msg) != QtWidgets.QMessageBox.StandardButton.Yes:
                return
            appids = {
                (g.steam_appid or compute_steam_appid(f'"{g.launch_cmd}"', g.title))
                for g in targets
            }
            excl = set(cfg.setdefault("steam", {}).get("excluded_games", []))
            for g in targets:
                excl.add(g.id)
                g.included = False
            cfg["steam"]["excluded_games"] = sorted(excl)
            save_cfg(cfg)
            save_cached_games(self._games)
            self._execute_steam_removal(appids, remove_all_emunas=False)
        else:
            msg = tr(lang, "steam_remove_all_confirm")
            if QtWidgets.QMessageBox.question(self, "EmuNAS", msg) != QtWidgets.QMessageBox.StandardButton.Yes:
                return
            self._execute_steam_removal(set(), remove_all_emunas=True)
