"""Stability regression tests for v5.1.1: safe Steam lifecycle, decoupled modals, dropdown collections, O(1) selection."""
import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtWidgets

from emunas.models import GameEntry
from emunas.services.steam_vdf import (
    close_steam_cleanly,
    list_steam_collections,
    remove_games_from_steam,
    serialize_shortcuts_vdf,
    sync_games_to_steam,
)
from emunas.ui.main_window import MainWindow
from emunas.ui.theme import UNIFIED_QSS, create_app_icon
from emunas.ui.view_steam import SteamView


def test_gaming_mode_never_kills_steam_and_sets_restart_required(tmp_path: Path, monkeypatch):
    calls = []
    monkeypatch.setenv("GAMESCOPE_WAYLAND_DISPLAY", "gamescope-0")
    monkeypatch.setattr("emunas.services.steam_vdf.is_steam_running", lambda: True)
    monkeypatch.setattr("emunas.services.steam_vdf.sh", lambda args, **kw: calls.append(list(args)) or type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})())
    monkeypatch.setattr("emunas.services.steam_vdf.save_cfg", lambda _c: None)

    assert close_steam_cleanly(lambda _m: None) is False
    assert calls == []

    cfg_dir = tmp_path / "userdata" / "1001" / "config"
    cfg_dir.mkdir(parents=True)
    game = GameEntry(
        id="switch:zelda",
        title="Zelda",
        system="Nintendo Switch",
        emulator_id="eden",
        rom_path="/roms/switch/zelda.nsp",
        launch_cmd="/e/Eden.AppImage",
        launch_args=["-f", "-g", "/roms/switch/zelda.nsp"],
        included=True,
    )
    res_sync = sync_games_to_steam(lambda _m: None, [game], cfg_dir, close_steam=True, cfg={"steam": {}})
    assert res_sync["restart_required"] is True
    assert res_sync["restarted_steam"] is False
    assert calls == []

    res_rem = remove_games_from_steam(lambda _m: None, {game.steam_appid}, cfg_dir, close_steam=True, cfg={"steam": {}})
    assert res_rem["restart_required"] is True
    assert res_rem["restarted_steam"] is False
    assert calls == []


def test_launched_from_steam_never_kills_steam(monkeypatch):
    calls = []
    monkeypatch.delenv("GAMESCOPE_WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("SteamAppId", "12345")
    monkeypatch.setattr("emunas.services.steam_vdf.is_steam_running", lambda: True)
    monkeypatch.setattr("emunas.services.steam_vdf.sh", lambda args, **kw: calls.append(list(args)) or type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})())

    assert close_steam_cleanly(lambda _m: None) is False
    assert calls == []


def test_desktop_mode_closes_gracefully_and_relaunches_steam_silent(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("GAMESCOPE_WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("SteamAppId", raising=False)
    monkeypatch.delenv("SteamGameId", raising=False)
    monkeypatch.delenv("STEAM_ZENITY", raising=False)
    monkeypatch.setattr("emunas.services.steam_vdf.is_gaming_mode", lambda: False)
    monkeypatch.setattr("emunas.services.steam_vdf.is_launched_from_steam", lambda: False)
    monkeypatch.setattr("emunas.services.steam_vdf.save_cfg", lambda _c: None)

    state = {"running": True, "calls": [], "relaunched": False}

    def fake_sh(args, **kw):
        state["calls"].append(list(args))
        if args[:2] == ["steam", "-shutdown"]:
            state["running"] = False
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr("emunas.services.steam_vdf.is_steam_running", lambda: state["running"])
    monkeypatch.setattr("emunas.services.steam_vdf.sh", fake_sh)
    monkeypatch.setattr("emunas.services.steam_vdf.relaunch_steam_silent", lambda _log=None: state.__setitem__("relaunched", True) or True)

    cfg_dir = tmp_path / "userdata" / "1001" / "config"
    cfg_dir.mkdir(parents=True)
    game = GameEntry(
        id="ps2:gow",
        title="God of War",
        system="PlayStation 2",
        emulator_id="pcsx2",
        rom_path="/roms/ps2/gow.chd",
        launch_cmd="/e/PCSX2.AppImage",
        launch_args=["/roms/ps2/gow.chd"],
        included=True,
    )
    res = sync_games_to_steam(lambda _m: None, [game], cfg_dir, close_steam=True, cfg={"steam": {}})
    assert res["restart_required"] is False
    assert res["restarted_steam"] is True
    assert state["relaunched"] is True
    # Must never send pkill -TERM -x steam during normal shutdown
    assert not any(c[:1] == ["pkill"] for c in state["calls"])


def test_run_async_closes_modal_before_on_done(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("emunas.config.CONF_FILE", tmp_path / "config.json")
    monkeypatch.setattr("emunas.ui.main_window.load_cfg", lambda: {
        "schema_version": 5,
        "roms_path": str(tmp_path / "Emulation" / "roms"),
        "lang": "es",
        "shares": [],
        "emulators": {},
        "custom_emulators": [],
        "steam": {"api_key": "", "excluded_games": [], "use_collections": True},
    })
    monkeypatch.setattr("emunas.ui.main_window.save_cfg", lambda _c: None)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    app.setStyleSheet(UNIFIED_QSS)
    win = MainWindow(create_app_icon())
    seen = {}

    def _on_done(res):
        active_modal = QtWidgets.QApplication.activeModalWidget()
        seen["active_modal"] = active_modal
        seen["res"] = res

    win.run_async("Test", lambda _log: 42, on_done=_on_done)
    assert seen["res"] == 42
    assert seen["active_modal"] is None
    win.close()


def test_multi_account_collections_and_non_editable_combo_with_inplace_selection(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    u1_cfg = home / ".steam" / "steam" / "userdata" / "111" / "config"
    u2_cfg = home / ".steam" / "steam" / "userdata" / "222" / "config"
    (u1_cfg / "cloudstorage").mkdir(parents=True)
    (u2_cfg / "cloudstorage").mkdir(parents=True)

    (u1_cfg / "cloudstorage" / "cloud-storage-namespace-1.json").write_text(
        json.dumps([[
            "user-collections.uc-1",
            {"key": "user-collections.uc-1", "timestamp": 1, "value": json.dumps({"id": "uc-1", "name": "Favoritos Deck", "added": [10]}), "version": "1"},
        ]]),
        encoding="utf-8",
    )
    (u2_cfg / "cloudstorage" / "cloud-storage-namespace-1.json").write_text(
        json.dumps([[
            "user-collections.uc-2",
            {"key": "user-collections.uc-2", "timestamp": 1, "value": json.dumps({"id": "uc-2", "name": "Mis Clásicos", "added": [20]}), "version": "1"},
        ]]),
        encoding="utf-8",
    )
    (u1_cfg / "shortcuts.vdf").write_bytes(serialize_shortcuts_vdf([{
        "appid": -100,
        "AppName": "TagGame",
        "Exe": '"/usr/bin/x"',
        "StartDir": '"/usr/bin"',
        "tags": {"0": "Cooperativo"},
    }]))

    all_cols = {c["name"] for c in list_steam_collections(home_override=home)}
    assert {"Favoritos Deck", "Mis Clásicos", "Cooperativo"}.issubset(all_cols)

    # Verify SteamView dropdown is non-editable, lists existing collections even when filtering Nintendo Switch,
    # and _select_visible updates cards in-place without recreating widgets.
    monkeypatch.setattr("emunas.ui.view_steam.save_cfg", lambda _c: None)
    monkeypatch.setattr("emunas.ui.view_steam.list_steam_collections", lambda: list_steam_collections(home_override=home))
    monkeypatch.setattr("emunas.ui.view_steam.get_synced_steam_appids", lambda: set())
    monkeypatch.setattr("emunas.ui.view_steam.find_steam_userdata_configs", lambda: [u1_cfg])
    monkeypatch.setattr("emunas.ui.view_steam.prepare_steam_for_write", lambda _log, close_steam=True: {"was_running": False, "closed": True, "restart_required": True, "can_relaunch": False})
    monkeypatch.setattr("emunas.ui.view_steam.sync_games_to_steam", lambda _log, games, *a, **kw: {"synced": sum(1 for g in games if g.included)})
    monkeypatch.setattr("emunas.ui.view_steam.save_cached_games", lambda *a, **kw: "now")
    monkeypatch.setattr("emunas.ui.view_steam.QtWidgets.QMessageBox.information", lambda *a, **kw: None)

    cfg = {
        "lang": "es",
        "roms_path": str(tmp_path / "roms"),
        "steam": {
            "api_key": "K",
            "excluded_games": ["switch:a"],
            "use_collections": True,
            "include_emulators": True,
            "console_collections": {},
            "game_collections": {},
            "custom_collections": ["Mi Colección Propia"],
        },
    }
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    view = SteamView(lambda: cfg, lambda title, fn, on_done=None: on_done(fn(lambda _m: None)) if on_done else fn(lambda _m: None))
    view._games = [
        GameEntry(id="switch:a", title="Zelda", system="Nintendo Switch", emulator_id="eden", rom_path="/r/a.nsp", launch_cmd="/e/Eden.AppImage", included=False),
        GameEntry(id="switch:b", title="Mario", system="Nintendo Switch", emulator_id="eden", rom_path="/r/b.nsp", launch_cmd="/e/Eden.AppImage", included=True),
    ]
    view._loaded_cache = True
    view.on_activated()

    assert view.cb_collection.isEditable() is False
    # Filter to Nintendo Switch and verify existing collections are selectable right in the dropdown
    sw_idx = view.cb_sys.findData("Nintendo Switch")
    assert sw_idx >= 0
    view.cb_sys.setCurrentIndex(sw_idx)

    combo_data = [view.cb_collection.itemData(i) for i in range(view.cb_collection.count())]
    for expected in ("Favoritos Deck", "Mis Clásicos", "Cooperativo", "Mi Colección Propia", "__none__", "__new__"):
        assert expected in combo_data, f"Missing {expected} in {combo_data}"

    # Verify in-place selection preserves the exact card widget instances
    card_a_before = view._cards_by_id["switch:a"]
    view._select_visible()
    assert view._cards_by_id["switch:a"] is card_a_before
    assert view._selected_ids == {"switch:a", "switch:b"}

    # Clicking Sync with excluded games selected re-includes them automatically
    view._on_sync_steam()
    assert view._games[0].included is True
    assert "switch:a" not in cfg["steam"]["excluded_games"]
    view.close()
    _ = app
