"""View 2: Streamlined 1-line Emulators view, AddCustomEmulatorDialog, and EmulatorSettingsDialog."""
from pathlib import Path
from typing import Callable, Optional

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PyQt6 import QtCore, QtGui, QtWidgets

from ..config import SYSTEM_NAMES, bios_dir, detect_roms_path, save_cfg
from ..emulators import (
    EXTENSION_SUGGESTIONS,
    get_all_emulators,
    remove_custom_emulator,
    suggest_extensions_for_system,
    upsert_custom_emulator,
)
from ..emulators.base import EmulatorPlugin
from ..i18n import tr
from ..services.bios import verify_bios
from ..services.config_merger import apply_emulator_profile
from ..services.emulator_manager import (
    apply_flatpak_nas_override,
    get_installed_flatpaks,
    install_or_update_emulator,
    is_emulator_installed,
    launch_emulator,
    uninstall_emulator,
)
from ..services.storage import is_saves_unified, link_unified_saves, switch_heavy_storage
from ..system import HOME
from .widgets import ActionCard, AsyncWorker, FeatureChip, StatusPill, make_pointing_cursor

_SYS_BADGE_MAP = {
    "lichii": "SWITCH 2",
    "eden": "SWITCH",
    "dolphin": "GC / WII",
    "cemu": "WII U",
    "duckstation": "PS1",
    "pcsx2": "PS2",
    "rpcs3": "PS3",
    "shadps4": "PS4",
    "xemu": "XBOX",
    "xenia": "XBOX 360",
}


def _open_dir(path: Path) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(path)))
    except Exception:
        pass


def _browse_dir_with_hidden(parent: QtWidgets.QWidget, title: str, start_dir: Optional[Path] = None) -> str:
    dlg = QtWidgets.QFileDialog(parent, title, str(start_dir or HOME))
    dlg.setFileMode(QtWidgets.QFileDialog.FileMode.Directory)
    dlg.setOption(QtWidgets.QFileDialog.Option.ShowDirsOnly, True)
    dlg.setOption(QtWidgets.QFileDialog.Option.DontUseNativeDialog, True)
    dlg.setFilter(QtCore.QDir.Filter.AllDirs | QtCore.QDir.Filter.NoDotAndDotDot | QtCore.QDir.Filter.Hidden)
    if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
        files = dlg.selectedFiles()
        return files[0] if files else ""
    return ""


class CustomEmulatorDialog(QtWidgets.QDialog):
    """Installs or updates an emulator binary from URL / GitHub repo or local .AppImage."""

    def __init__(self, plugin: EmulatorPlugin, cfg: dict, parent=None):
        super().__init__(parent)
        self.plugin = plugin
        self.cfg = cfg
        self.lang = cfg.get("lang", "es")
        self.selected_url = ""
        self.selected_file = ""

        self.setWindowTitle(f"{plugin.name} — {tr(self.lang, 'emu_custom_title')}")
        self.setMinimumWidth(480)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        saved_url = cfg.get("emulators", {}).get(plugin.id, {}).get("custom_url", "") or plugin.github_repo
        lay.addWidget(QtWidgets.QLabel(tr(self.lang, "emu_custom_url_label")))
        self.ed_url = QtWidgets.QLineEdit(saved_url)
        self.ed_url.setPlaceholderText("https://github.com/owner/repo  o  https://.../Emulator.AppImage")
        lay.addWidget(self.ed_url)

        lay.addWidget(QtWidgets.QLabel(tr(self.lang, "emu_custom_file_label")))
        file_row = QtWidgets.QHBoxLayout()
        self.ed_file = QtWidgets.QLineEdit()
        self.ed_file.setPlaceholderText("/home/deck/Downloads/Emulator.AppImage")
        btn_pick = QtWidgets.QPushButton(tr(self.lang, "btn_browse"))
        make_pointing_cursor(btn_pick)
        btn_pick.clicked.connect(self._pick_file)
        file_row.addWidget(self.ed_file, 1)
        file_row.addWidget(btn_pick)
        lay.addLayout(file_row)

        btns = QtWidgets.QHBoxLayout()
        btns.addStretch(1)
        btn_cancel = QtWidgets.QPushButton(tr(self.lang, "btn_cancel"))
        btn_ok = QtWidgets.QPushButton(tr(self.lang, "emu_install"))
        btn_ok.setObjectName("primaryBtn")
        make_pointing_cursor(btn_cancel)
        make_pointing_cursor(btn_ok)
        btn_cancel.clicked.connect(self.reject)
        btn_ok.clicked.connect(self._accept)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_ok)
        lay.addLayout(btns)

    def _pick_file(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            self.plugin.name,
            str(HOME),
            "AppImage / Binary (*.AppImage *.appimage *.sh *);;All Files (*)",
        )
        if path:
            self.ed_file.setText(path)

    def _accept(self) -> None:
        self.selected_url = self.ed_url.text().strip()
        self.selected_file = self.ed_file.text().strip()
        if not self.selected_url and not self.selected_file:
            return
        self.accept()


class AddCustomEmulatorDialog(QtWidgets.QDialog):
    """Dialog to register a user-added emulator with auto-suggested ROM extensions & symlink save unification."""

    def __init__(self, cfg: dict, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.lang = cfg.get("lang", "es")
        self.spec: dict = {}
        self.local_file: str = ""
        self._exts_edited_manually = False

        self.setWindowTitle(tr(self.lang, "emu_add_title"))
        self.setMinimumWidth(520)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        form = QtWidgets.QFormLayout()
        form.setSpacing(10)

        self.ed_name = QtWidgets.QLineEdit()
        self.ed_name.setPlaceholderText("Azahar (3DS)")

        self.cb_system = QtWidgets.QComboBox()
        self.cb_system.setEditable(True)
        for sys_key in sorted(set(SYSTEM_NAMES) | set(EXTENSION_SUGGESTIONS)):
            self.cb_system.addItem(f"{sys_key}  —  {SYSTEM_NAMES.get(sys_key, sys_key.upper())}", sys_key)
        self.cb_system.setCurrentIndex(self.cb_system.findData("3ds") if self.cb_system.findData("3ds") >= 0 else 0)

        self.ed_exts = QtWidgets.QLineEdit(", ".join(suggest_extensions_for_system("3ds")))
        self.ed_exts.textEdited.connect(lambda _t: setattr(self, "_exts_edited_manually", True))
        self.cb_system.currentTextChanged.connect(self._on_system_changed)

        src_row = QtWidgets.QHBoxLayout()
        self.ed_source = QtWidgets.QLineEdit()
        self.ed_source.setPlaceholderText("owner/repo  o  /home/deck/Downloads/Emulator.AppImage")
        btn_src = QtWidgets.QPushButton(tr(self.lang, "btn_browse"))
        make_pointing_cursor(btn_src)
        btn_src.clicked.connect(self._browse_source)
        src_row.addWidget(self.ed_source, 1)
        src_row.addWidget(btn_src)

        saves_row = QtWidgets.QHBoxLayout()
        self.ed_saves = QtWidgets.QLineEdit()
        self.ed_saves.setPlaceholderText("~/.local/share/azahar-emu/sdmc")
        btn_saves = QtWidgets.QPushButton(tr(self.lang, "btn_browse"))
        make_pointing_cursor(btn_saves)
        btn_saves.clicked.connect(self._browse_saves)
        saves_row.addWidget(self.ed_saves, 1)
        saves_row.addWidget(btn_saves)

        self.ed_args = QtWidgets.QLineEdit('"{rom}"')

        form.addRow(tr(self.lang, "emu_add_name"), self.ed_name)
        form.addRow(tr(self.lang, "emu_add_system"), self.cb_system)
        form.addRow(tr(self.lang, "emu_add_exts"), self.ed_exts)
        form.addRow(tr(self.lang, "emu_add_source"), src_row)
        form.addRow(tr(self.lang, "emu_add_saves"), saves_row)
        form.addRow(tr(self.lang, "emu_add_args"), self.ed_args)
        lay.addLayout(form)

        btns = QtWidgets.QHBoxLayout()
        btns.addStretch(1)
        btn_cancel = QtWidgets.QPushButton(tr(self.lang, "btn_cancel"))
        btn_save = QtWidgets.QPushButton(tr(self.lang, "btn_save"))
        btn_save.setObjectName("primaryBtn")
        make_pointing_cursor(btn_cancel)
        make_pointing_cursor(btn_save)
        btn_cancel.clicked.connect(self.reject)
        btn_save.clicked.connect(self._accept)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_save)
        lay.addLayout(btns)

    def _current_sys_id(self) -> str:
        txt = self.cb_system.currentText().strip()
        if "—" in txt:
            return txt.split("—", 1)[0].strip().lower()
        return txt.lower()

    def _on_system_changed(self, _txt: str) -> None:
        if self._exts_edited_manually:
            return
        sys_id = self._current_sys_id()
        if sys_id:
            self.ed_exts.setText(", ".join(suggest_extensions_for_system(sys_id)))

    def _browse_source(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            tr(self.lang, "emu_add_source"),
            str(HOME),
            "AppImage / Executable (*.AppImage *.appimage *.sh *);;All Files (*)",
        )
        if path:
            self.ed_source.setText(path)

    def _browse_saves(self) -> None:
        chosen = _browse_dir_with_hidden(self, tr(self.lang, "emu_add_saves"), HOME / ".local" / "share")
        if chosen:
            self.ed_saves.setText(chosen)

    def _accept(self) -> None:
        name = self.ed_name.text().strip()
        sys_id = self._current_sys_id()
        if not name or not sys_id:
            return
        src_val = self.ed_source.text().strip()
        is_local = bool(src_val and Path(src_val).expanduser().is_file())
        self.local_file = str(Path(src_val).expanduser()) if is_local else ""
        self.spec = {
            "name": name,
            "system": sys_id,
            "rom_extensions": [x.strip() for x in self.ed_exts.text().replace(" ", ",").split(",") if x.strip()],
            "custom_url": "" if is_local else src_val,
            "launch_args_template": self.ed_args.text().strip() or '"{rom}"',
            "saves_native_path": self.ed_saves.text().strip(),
        }
        self.accept()


class EmulatorSettingsDialog(QtWidgets.QDialog):
    """Per-emulator settings dialog (⚙): custom/native saves symlink, heavy storage, source, BIOS, uninstall."""

    def __init__(
        self,
        plugin: EmulatorPlugin,
        cfg: dict,
        installed: bool,
        run_async: Callable,
        on_changed: Callable[[], None],
        parent=None,
    ):
        super().__init__(parent)
        self.plugin = plugin
        self.cfg = cfg
        self.installed = installed
        self.run_async = run_async
        self.on_changed = on_changed
        self.lang = cfg.get("lang", "es")
        self.setWindowTitle(tr(self.lang, "emu_settings_title", name=plugin.name))
        self.setMinimumWidth(520)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(14)

        emu_st = cfg.setdefault("emulators", {}).setdefault(plugin.id, {})

        # Saves path + symlink linker
        lay.addWidget(QtWidgets.QLabel(tr(self.lang, "emu_saves_path_label")))
        saves_row = QtWidgets.QHBoxLayout()
        default_save_disp = emu_st.get("custom_saves_path", "") or (
            plugin.effective_saves_map()[0][0] if plugin.effective_saves_map() else ""
        )
        self.ed_saves = QtWidgets.QLineEdit(default_save_disp)
        self.ed_saves.setPlaceholderText("~/.local/share/.../saves")
        btn_pick_saves = QtWidgets.QPushButton(tr(self.lang, "btn_browse"))
        btn_link_saves = QtWidgets.QPushButton(tr(self.lang, "emu_link_saves_btn"))
        btn_link_saves.setObjectName("primaryBtn")
        make_pointing_cursor(btn_pick_saves)
        make_pointing_cursor(btn_link_saves)
        btn_pick_saves.clicked.connect(self._pick_saves_dir)
        btn_link_saves.clicked.connect(self._link_saves_now)
        saves_row.addWidget(self.ed_saves, 1)
        saves_row.addWidget(btn_pick_saves)
        saves_row.addWidget(btn_link_saves)
        lay.addLayout(saves_row)

        # Editable Steam launch parameters per emulator
        lay.addWidget(QtWidgets.QLabel(tr(self.lang, "emu_launch_args_label")))
        args_row = QtWidgets.QHBoxLayout()
        cur_args = emu_st.get("custom_launch_args") or plugin.launch_args_template
        self.ed_launch_args = QtWidgets.QLineEdit(cur_args)
        btn_save_args = QtWidgets.QPushButton(tr(self.lang, "btn_save"))
        make_pointing_cursor(btn_save_args)
        btn_save_args.clicked.connect(self._save_launch_args)
        args_row.addWidget(self.ed_launch_args, 1)
        args_row.addWidget(btn_save_args)
        lay.addLayout(args_row)

        # Heavy storage toggle (only when supported)
        if plugin.heavy_storage_name:
            stor_row = QtWidgets.QHBoxLayout()
            stor_row.addWidget(QtWidgets.QLabel(f"{tr(self.lang, 'emu_storage_label')} ({plugin.heavy_storage_name}):"))
            self.cb_stor = QtWidgets.QComboBox()
            self.cb_stor.addItem(tr(self.lang, "emu_storage_local"), "local")
            self.cb_stor.addItem(tr(self.lang, "emu_storage_nas"), "nas")
            s_idx = self.cb_stor.findData(emu_st.get("storage_location", "local"))
            if s_idx >= 0:
                self.cb_stor.setCurrentIndex(s_idx)
            self.cb_stor.currentIndexChanged.connect(lambda _i: self._switch_storage(self.cb_stor.currentData()))
            stor_row.addWidget(self.cb_stor)
            stor_row.addStretch(1)
            lay.addLayout(stor_row)

        # Action buttons
        btn_src = QtWidgets.QPushButton(tr(self.lang, "emu_change_source_btn"))
        make_pointing_cursor(btn_src)
        btn_src.clicked.connect(self._change_source)
        lay.addWidget(btn_src)

        if plugin.bios_requirements:
            sub = bios_dir(cfg) / plugin.bios_requirements[0].subdir
            btn_bios = QtWidgets.QPushButton(tr(self.lang, "emu_open_sys_bios_btn"))
            make_pointing_cursor(btn_bios)
            btn_bios.clicked.connect(lambda p=sub: _open_dir(p))
            lay.addWidget(btn_bios)

        if not plugin.is_custom:
            btn_prof = QtWidgets.QPushButton(tr(self.lang, "emu_apply_profile"))
            make_pointing_cursor(btn_prof)
            btn_prof.clicked.connect(self._reapply_profile)
            lay.addWidget(btn_prof)

        bottom = QtWidgets.QHBoxLayout()
        if installed:
            btn_uninst = QtWidgets.QPushButton(tr(self.lang, "emu_uninstall"))
            btn_uninst.setObjectName("dangerBtn")
            make_pointing_cursor(btn_uninst)
            btn_uninst.clicked.connect(self._uninstall)
            bottom.addWidget(btn_uninst)

        if plugin.is_custom:
            btn_rem = QtWidgets.QPushButton(tr(self.lang, "emu_remove_custom"))
            btn_rem.setObjectName("dangerBtn")
            make_pointing_cursor(btn_rem)
            btn_rem.clicked.connect(self._remove_custom)
            bottom.addWidget(btn_rem)

        bottom.addStretch(1)
        btn_close = QtWidgets.QPushButton(tr(self.lang, "btn_close"))
        make_pointing_cursor(btn_close)
        btn_close.clicked.connect(self.accept)
        bottom.addWidget(btn_close)
        lay.addLayout(bottom)

    def _pick_saves_dir(self) -> None:
        chosen = _browse_dir_with_hidden(self, tr(self.lang, "emu_saves_path_label"), HOME / ".local" / "share")
        if chosen:
            self.ed_saves.setText(chosen)

    def _save_launch_args(self) -> None:
        val = self.ed_launch_args.text().strip() or self.plugin.launch_args_template
        emu_st = self.cfg.setdefault("emulators", {}).setdefault(self.plugin.id, {})
        emu_st["custom_launch_args"] = val
        if self.plugin.is_custom:
            for spec in self.cfg.get("custom_emulators", []):
                if isinstance(spec, dict) and spec.get("id") == self.plugin.id:
                    spec["launch_args_template"] = val
        save_cfg(self.cfg)
        self.on_changed()

    def _link_saves_now(self) -> None:
        path_str = self.ed_saves.text().strip()
        emu_st = self.cfg.setdefault("emulators", {}).setdefault(self.plugin.id, {})
        emu_st["custom_saves_path"] = path_str
        if self.plugin.is_custom:
            for spec in self.cfg.get("custom_emulators", []):
                if isinstance(spec, dict) and spec.get("id") == self.plugin.id:
                    spec["saves_native_path"] = path_str
        save_cfg(self.cfg)
        target = link_unified_saves(self.plugin, self.cfg)
        self.on_changed()
        QtWidgets.QMessageBox.information(self, self.plugin.name, f"Symlink OK → {target}")

    def _switch_storage(self, loc: str) -> None:
        prev_loc = self.cfg.get("emulators", {}).get(self.plugin.id, {}).get("storage_location", "local")
        if loc == prev_loc:
            return

        def _revert(_err: str) -> None:
            self.cb_stor.blockSignals(True)
            idx = self.cb_stor.findData(prev_loc)
            if idx >= 0:
                self.cb_stor.setCurrentIndex(idx)
            self.cb_stor.blockSignals(False)

        self.run_async(
            self.plugin.name,
            lambda log: switch_heavy_storage(log, self.plugin, self.cfg, loc),
            on_done=lambda _: self.on_changed(),
            on_error=_revert,
        )

    def _change_source(self) -> None:
        dlg = CustomEmulatorDialog(self.plugin, self.cfg, self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self.run_async(
                self.plugin.name,
                lambda log: install_or_update_emulator(
                    log,
                    self.plugin,
                    self.cfg,
                    custom_url=dlg.selected_url or None,
                    local_appimage=dlg.selected_file or None,
                ),
                on_done=lambda _: self.on_changed(),
            )

    def _reapply_profile(self) -> None:
        self.run_async(
            self.plugin.name,
            lambda _log: apply_emulator_profile(self.plugin, self.cfg),
            on_done=lambda _: self.on_changed(),
        )

    def _uninstall(self) -> None:
        uninstall_emulator(self.plugin, self.cfg)
        self.on_changed()
        self.accept()

    def _remove_custom(self) -> None:
        uninstall_emulator(self.plugin, self.cfg)
        remove_custom_emulator(self.cfg, self.plugin.id)
        save_cfg(self.cfg)
        self.on_changed()
        self.accept()


class EmulatorsView(QtWidgets.QWidget):
    """View 2: Compact 1-line emulator rows + Add Custom Emulator + EmulatorSettingsDialog."""

    def __init__(self, get_cfg: Callable[[], dict], run_async: Callable, parent=None):
        super().__init__(parent)
        self.get_cfg = get_cfg
        self.run_async = run_async
        self._flatpak_set: Optional[set[str]] = None
        self._bg_workers: list[AsyncWorker] = []
        self._loaded = False
        self._filter_mode = "all"  # "all" | "installed"

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(26, 22, 26, 22)
        lay.setSpacing(14)

        # Clean 1-line header
        hdr = QtWidgets.QHBoxLayout()
        hdr.setSpacing(8)
        self.lbl_title = QtWidgets.QLabel()
        self.lbl_title.setObjectName("viewTitle")
        hdr.addWidget(self.lbl_title)
        hdr.addSpacing(8)

        self.btn_flt_all = QtWidgets.QPushButton()
        self.btn_flt_inst = QtWidgets.QPushButton()
        for b, mode in ((self.btn_flt_all, "all"), (self.btn_flt_inst, "installed")):
            b.setObjectName("segmentedBtn")
            make_pointing_cursor(b)
            b.clicked.connect(lambda _=False, m=mode: self._set_filter(m))
        hdr.addWidget(self.btn_flt_all)
        hdr.addWidget(self.btn_flt_inst)
        hdr.addStretch(1)

        self.btn_bios_dir = QtWidgets.QPushButton()
        self.btn_add_custom = QtWidgets.QPushButton()
        self.btn_apply_all = QtWidgets.QPushButton()
        self.btn_apply_all.setObjectName("primaryBtn")
        for b in (self.btn_bios_dir, self.btn_add_custom, self.btn_apply_all):
            make_pointing_cursor(b)
        self.btn_bios_dir.clicked.connect(lambda: _open_dir(bios_dir(self.get_cfg())))
        self.btn_add_custom.clicked.connect(self._on_add_custom)
        self.btn_apply_all.clicked.connect(self._apply_all_profiles)

        hdr.addWidget(self.btn_bios_dir)
        hdr.addWidget(self.btn_add_custom)
        hdr.addWidget(self.btn_apply_all)
        lay.addLayout(hdr)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        self.cards_host = QtWidgets.QWidget()
        self.cards_lay = QtWidgets.QVBoxLayout(self.cards_host)
        self.cards_lay.setContentsMargins(0, 0, 0, 0)
        self.cards_lay.setSpacing(8)
        self.cards_lay.addStretch(1)
        scroll.setWidget(self.cards_host)
        lay.addWidget(scroll, 1)

        self.retranslate()

    def on_activated(self) -> None:
        if not self._loaded:
            self._loaded = True
            self.rebuild_cards()
            self.refresh_async(force_flatpak=False)

    def refresh_async(self, force_flatpak: bool = False) -> None:
        worker = AsyncWorker(lambda _log: get_installed_flatpaks(force_refresh=force_flatpak), self)
        self._bg_workers.append(worker)

        def _done(fp_set: set[str]):
            if worker in self._bg_workers:
                self._bg_workers.remove(worker)
            self._flatpak_set = fp_set
            self.rebuild_cards()

        worker.finished_ok.connect(_done)
        worker.failed.connect(lambda _e: self._bg_workers.remove(worker) if worker in self._bg_workers else None)
        worker.start()

    def _set_filter(self, mode: str) -> None:
        self._filter_mode = mode
        self.rebuild_cards()

    def retranslate(self) -> None:
        lang = self.get_cfg().get("lang", "es")
        self.lbl_title.setText(tr(lang, "emu_title"))
        self.btn_bios_dir.setText(tr(lang, "emu_open_bios_dir"))
        self.btn_add_custom.setText(tr(lang, "emu_add_custom"))
        self.btn_apply_all.setText(tr(lang, "emu_apply_all"))
        self.rebuild_cards()

    def _update_filter_buttons(self, total: int, inst_cnt: int) -> None:
        lang = self.get_cfg().get("lang", "es")
        self.btn_flt_all.setText(tr(lang, "emu_filter_all", n=total))
        self.btn_flt_inst.setText(tr(lang, "emu_filter_installed", n=inst_cnt))
        for b, mode in ((self.btn_flt_all, "all"), (self.btn_flt_inst, "installed")):
            b.setProperty("active", self._filter_mode == mode)
            b.style().unpolish(b)
            b.style().polish(b)

    def rebuild_cards(self) -> None:
        cfg = self.get_cfg()
        lang = cfg.get("lang", "es")
        b_root = bios_dir(cfg)
        fp_set = self._flatpak_set if self._flatpak_set is not None else set()

        all_plugins = get_all_emulators(cfg)
        rows_data: list[tuple[EmulatorPlugin, bool, str]] = []
        inst_count = 0
        for p in all_plugins:
            inst, mode = is_emulator_installed(p, cfg, flatpak_set=fp_set)
            if inst:
                inst_count += 1
            rows_data.append((p, inst, mode))

        self._update_filter_buttons(len(all_plugins), inst_count)

        while self.cards_lay.count() > 1:
            item = self.cards_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for plugin, installed, mode in rows_data:
            if self._filter_mode == "installed" and not installed:
                continue

            card = ActionCard()
            card.setFixedHeight(58)
            rl = QtWidgets.QHBoxLayout(card)
            rl.setContentsMargins(14, 8, 14, 8)
            rl.setSpacing(10)

            # 1. System Badge (88px)
            sys_txt = _SYS_BADGE_MAP.get(plugin.id) or (
                f"{plugin.systems[0].upper()} ★" if plugin.is_custom and plugin.systems else "CUSTOM"
            )
            badge = FeatureChip(sys_txt, "purple" if plugin.is_custom else "blue")
            badge.setFixedWidth(88)
            rl.addWidget(badge)

            # 2. Name + short subtitle (165px)
            name_box = QtWidgets.QVBoxLayout()
            name_box.setSpacing(1)
            short_name = plugin.name.split(" (", 1)[0]
            lbl_n = QtWidgets.QLabel(short_name)
            lbl_n.setStyleSheet("font-size: 13px; font-weight: 700; color: #f1f5f9;")
            emu_st = cfg.setdefault("emulators", {}).setdefault(plugin.id, {})
            if installed:
                ver = emu_st.get("installed_version", "")
                sub_txt = ("Flatpak" if mode == "flatpak" else f"AppImage {ver}".strip())
            else:
                sub_txt = ", ".join(plugin.rom_extensions[:3])
            lbl_sub = QtWidgets.QLabel(sub_txt)
            lbl_sub.setStyleSheet("font-size: 11px; color: #64748b;")
            name_box.addWidget(lbl_n)
            name_box.addWidget(lbl_sub)
            name_wrap = QtWidgets.QWidget()
            name_wrap.setFixedWidth(165)
            name_wrap.setLayout(name_box)
            rl.addWidget(name_wrap)

            # 3. Unified Saves Pill
            unified = is_saves_unified(plugin, cfg)
            saves_pill = StatusPill(
                tr(lang, "emu_saves_unified") if unified else tr(lang, "emu_saves_unlinked"),
                "green" if unified else "muted",
            )
            rl.addWidget(saves_pill)

            # 4. Clickable BIOS Pill
            if plugin.bios_requirements:
                bios_info = verify_bios(plugin, b_root)
                if bios_info["status"] == "ok":
                    bios_w = StatusPill(tr(lang, "emu_bios_ok"), "green")
                    rl.addWidget(bios_w)
                elif bios_info["status"] == "missing":
                    missing_str = ", ".join(bios_info["missing"])
                    target_bios = b_root / plugin.bios_requirements[0].subdir
                    btn_bios = QtWidgets.QPushButton(tr(lang, "emu_bios_missing", missing=missing_str))
                    btn_bios.setStyleSheet(
                        "QPushButton { color: #fbbf24; background-color: rgba(245, 158, 11, 0.14); "
                        "border: 1px solid rgba(245, 158, 11, 0.35); border-radius: 10px; "
                        "padding: 3px 9px; font-size: 11px; font-weight: 600; min-height: 16px; }"
                        "QPushButton:hover { background-color: rgba(245, 158, 11, 0.25); border-color: #f59e0b; }"
                    )
                    make_pointing_cursor(btn_bios)
                    btn_bios.clicked.connect(lambda _=False, p=target_bios: _open_dir(p))
                    rl.addWidget(btn_bios)
                else:
                    bios_w = StatusPill(tr(lang, "emu_bios_optional"), "muted")
                    rl.addWidget(bios_w)

            rl.addStretch(1)

            # 5. Contextual Right Actions
            if installed:
                if not plugin.is_custom:
                    cb_prof = QtWidgets.QComboBox()
                    cb_prof.setFixedWidth(108)
                    cb_prof.addItem(tr(lang, "emu_profile_auto"), "auto")
                    cb_prof.addItem(tr(lang, "emu_profile_deck"), "steam_deck")
                    cb_prof.addItem(tr(lang, "emu_profile_pc"), "steam_machine")
                    cur_prof = emu_st.get("profile", "auto")
                    p_idx = cb_prof.findData(cur_prof)
                    if p_idx >= 0:
                        cb_prof.setCurrentIndex(p_idx)
                    cb_prof.currentIndexChanged.connect(
                        lambda _i, p=plugin, c=cb_prof: self._on_profile_changed(p, c.currentData())
                    )
                    rl.addWidget(cb_prof)

                btn_launch = QtWidgets.QPushButton(tr(lang, "emu_launch"))
                make_pointing_cursor(btn_launch)
                btn_launch.clicked.connect(lambda _=False, p=plugin: self._launch(p))
                rl.addWidget(btn_launch)
            else:
                has_url = bool(plugin.github_repo or emu_st.get("custom_url"))
                btn_inst = QtWidgets.QPushButton(tr(lang, "emu_install"))
                if has_url:
                    btn_inst.setObjectName("primaryBtn")
                make_pointing_cursor(btn_inst)
                btn_inst.clicked.connect(
                    lambda _=False, p=plugin, hu=has_url: self._install_github(p) if hu else self._choose_custom(p)
                )
                rl.addWidget(btn_inst)

            btn_gear = QtWidgets.QPushButton("⚙")
            btn_gear.setFixedWidth(36)
            make_pointing_cursor(btn_gear)
            btn_gear.clicked.connect(lambda _=False, p=plugin, inst=installed: self._open_settings(p, inst))
            rl.addWidget(btn_gear)

            self.cards_lay.insertWidget(self.cards_lay.count() - 1, card)

    def _on_add_custom(self) -> None:
        cfg = self.get_cfg()
        dlg = AddCustomEmulatorDialog(cfg, self)
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        spec = upsert_custom_emulator(cfg, dlg.spec)
        plugin = next((e for e in get_all_emulators(cfg) if e.id == spec["id"]), None)
        if plugin is None:
            return

        # Ensure system roms folder exists locally when writable
        try:
            (Path(cfg.get("roms_path") or detect_roms_path()).expanduser() / spec["system"]).mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

        def _after_binary():
            if spec.get("saves_native_path"):
                link_unified_saves(plugin, cfg)
            save_cfg(cfg)
            self.rebuild_cards()

        if dlg.local_file:
            self.run_async(
                plugin.name,
                lambda log: install_or_update_emulator(log, plugin, cfg, local_appimage=dlg.local_file),
                on_done=lambda _: _after_binary(),
            )
        elif spec.get("custom_url"):
            self.run_async(
                plugin.name,
                lambda log: install_or_update_emulator(log, plugin, cfg, custom_url=spec["custom_url"]),
                on_done=lambda _: _after_binary(),
            )
        else:
            _after_binary()

    def _open_settings(self, plugin: EmulatorPlugin, installed: bool) -> None:
        dlg = EmulatorSettingsDialog(
            plugin,
            self.get_cfg(),
            installed,
            self.run_async,
            self.rebuild_cards,
            self,
        )
        dlg.exec()

    def _launch(self, plugin: EmulatorPlugin) -> None:
        try:
            launch_emulator(plugin, self.get_cfg())
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, "EmuNAS", str(e))

    def _install_github(self, plugin: EmulatorPlugin) -> None:
        cfg = self.get_cfg()
        self.run_async(
            plugin.name,
            lambda log: install_or_update_emulator(log, plugin, cfg),
            on_done=lambda _: self.rebuild_cards(),
        )

    def _choose_custom(self, plugin: EmulatorPlugin) -> None:
        cfg = self.get_cfg()
        dlg = CustomEmulatorDialog(plugin, cfg, self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self.run_async(
                plugin.name,
                lambda log: install_or_update_emulator(
                    log,
                    plugin,
                    cfg,
                    custom_url=dlg.selected_url or None,
                    local_appimage=dlg.selected_file or None,
                ),
                on_done=lambda _: self.rebuild_cards(),
            )

    def _on_profile_changed(self, plugin: EmulatorPlugin, prof: str) -> None:
        cfg = self.get_cfg()
        cfg.setdefault("emulators", {}).setdefault(plugin.id, {})["profile"] = prof
        save_cfg(cfg)

    def _apply_all_profiles(self) -> None:
        cfg = self.get_cfg()

        def _job(log):
            for plugin in get_all_emulators(cfg):
                log(plugin.name)
                apply_emulator_profile(plugin, cfg)
                _, mode = is_emulator_installed(plugin, cfg, flatpak_set=self._flatpak_set)
                if mode == "flatpak":
                    apply_flatpak_nas_override(plugin, cfg)

        self.run_async(tr(cfg.get("lang", "es"), "emu_apply_all"), _job, on_done=lambda _: self.rebuild_cards())
