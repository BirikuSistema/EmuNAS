"""Headless PySide6 offscreen UI tests for MainWindow and all 4 views in ES and EN."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtWidgets

from emunas.ui.main_window import MainWindow
from emunas.ui.theme import UNIFIED_QSS, create_app_icon


def test_mainwindow_all_views_es_and_en(tmp_path, monkeypatch):
    monkeypatch.setattr("emunas.config.CONF_FILE", tmp_path / "config.json")
    monkeypatch.setattr("emunas.ui.main_window.load_cfg", lambda: {
        "schema_version": 5,
        "nas_ip": "",
        "steam_ip": "",
        "smb_user": "",
        "roms_path": str(tmp_path / "Emulation" / "roms"),
        "lang": "es",
        "saves_sync_interval_min": 5,
        "max_saves_backups": 20,
        "shares": [],
        "emulators": {},
        "custom_emulators": [],
        "steam": {"api_key": "", "excluded_games": [], "use_collections": True},
    })
    monkeypatch.setattr("emunas.ui.main_window.save_cfg", lambda _c: None)

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    app.setStyleSheet(UNIFIED_QSS)
    win = MainWindow(create_app_icon())

    for idx in range(4):
        win.switch_view(idx)
        assert win.stack.currentIndex() == idx

    # Switch language to English and retranslate all views
    win.cfg["lang"] = "en"
    win._retranslate_all()
    assert win.nav_buttons[0].text().strip() == "NAS Space"
    assert win.nav_buttons[1].text().strip() == "Emulators"
    assert win.nav_buttons[2].text().strip() == "Steam Library"
    assert win.nav_buttons[3].text().strip() == "Saves & Backups"
    win.close()
