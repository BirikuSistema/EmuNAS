"""Comprehensive EmuNAS v5.0 Suite verification tests."""
import json
import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtWidgets

from emunas.config import (
    get_max_saves_backups,
    get_saves_sync_interval,
    migrate_config,
    mount_options,
)
from emunas.emulators import get_all_emulators, get_emulator, remove_custom_emulator, upsert_custom_emulator
from emunas.models import GameEntry
from emunas.services.artwork import scan_games
from emunas.services.config_merger import apply_emulator_profile
from emunas.services.mounts import saves_sync_timer_content, update_saves_sync_timer
from emunas.services.saves import create_saves_backup, list_saves_backups, prune_backups_to_limit, sync_saves_for_share
from emunas.services.steam_vdf import (
    compute_steam_appid,
    list_steam_collections,
    parse_shortcuts_vdf,
    parse_text_vdf,
    sync_games_to_steam,
)
from emunas.services.storage import is_saves_unified, link_unified_saves, reconcile_switch_save_profiles
from emunas.ui.main_window import MainWindow
from emunas.ui.theme import UNIFIED_QSS, create_app_icon
from emunas.ui.view_emulators import AddCustomEmulatorDialog, EmulatorSettingsDialog
from emunas.ui.view_steam import SteamGridApiKeyDialog


def test_master_plan_v5_exists_and_old_docs_removed():
    repo_root = Path(__file__).resolve().parent.parent
    assert (repo_root / "PLAN_V5.md").is_file()
    assert not (repo_root / "PLAN_V4.md").exists()
    assert not (repo_root / "TODO.md").exists()


def test_migrate_v4_to_v5_single_rw_share():
    legacy = {
        "schema_version": 4,
        "nas_ip": "192.168.1.50",
        "shares": [
            {
                "id": "dolphin_extra",
                "name": "Movies",
                "protocol": "smb",
                "remote": "Movies",
                "dolphin_only": True,
                "read_only": True,
            },
            {
                "id": "emulation",
                "name": "Emulation",
                "protocol": "nfs",
                "remote": "/volume1/Emulation",
                "subdir": "roms",
                "mode": "systems",
                "systems": ["switch", "ps2"],
                "sync_all_roms": True,
                "read_only": True,
                "dolphin_only": False,
                "sync_saves": True,
            },
            {
                "id": "secondary_share",
                "name": "Secondary",
                "protocol": "nfs",
                "remote": "/volume1/Extra",
            },
        ],
    }

    migrated = migrate_config(legacy)
    assert migrated["schema_version"] == 5
    assert migrated["saves_sync_interval_min"] == 5
    assert migrated["max_saves_backups"] == 20
    assert len(migrated["shares"]) == 1
    sh = migrated["shares"][0]
    assert sh["id"] == "emulation"
    for removed in ("read_only", "dolphin_only", "mode", "target", "systems", "sync_all_roms"):
        assert removed not in sh

    nfs_opts = mount_options({"protocol": "nfs", "read_only": True})
    assert nfs_opts.startswith("rw,")
    assert ",ro," not in f",{nfs_opts},"
    smb_opts = mount_options({"protocol": "smb", "read_only": True}, guest_smb=True)
    assert ",ro," not in f",{smb_opts},"


def test_all_10_emulators_unify_saves_and_sync_to_nas(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    emu_base = tmp_path / "Emulation"
    nas_base = tmp_path / "nas_emulation"
    nas_base.mkdir(parents=True)
    (nas_base / "saves").mkdir()
    (nas_base / "saves_backups").mkdir()

    monkeypatch.setattr("emunas.services.saves._saves_nas_dir", lambda _s: nas_base / "saves")
    monkeypatch.setattr("emunas.services.saves._saves_nas_backups_dir", lambda _s: nas_base / "saves_backups")

    cfg = {
        "schema_version": 5,
        "roms_path": str(emu_base / "roms"),
        "shares": [{"id": "emulation", "name": "Emulation", "sync_saves": True}],
        "emulators": {},
        "custom_emulators": [],
    }

    # Pre-seed xemu eeprom.bin to ensure file-save migration works cleanly without dangling symlink
    xemu_eeprom = home / ".local" / "share" / "xemu" / "xemu" / "eeprom.bin"
    xemu_eeprom.parent.mkdir(parents=True)
    xemu_eeprom.write_bytes(b"XEMU_EEPROM")

    for plugin in get_all_emulators(cfg):
        cfg_file = apply_emulator_profile(plugin, cfg, profile_override="steam_deck", home_override=home)
        assert is_saves_unified(plugin, cfg, home_override=home), f"{plugin.id} saves not unified"
        assert cfg_file.is_file()

    # Verify Eden & Lichii write physically into Emulation/saves via <nand_directory>/user/save
    for sw_id in ("eden", "lichii"):
        marker = emu_base / "storage" / sw_id / "nand" / "user" / "save" / "00000000" / "slot.bin"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_bytes(b"SW_SAVE")
        assert (emu_base / "saves" / sw_id / "nand" / "user" / "save" / "00000000" / "slot.bin").read_bytes() == b"SW_SAVE"

    # Verify Dolphin separates GC and Wii save directories
    (home / ".local" / "share" / "dolphin-emu" / "GC" / "CardA.raw").write_bytes(b"GC_DATA")
    (home / ".local" / "share" / "dolphin-emu" / "Wii" / "title.bin").write_bytes(b"WII_DATA")
    assert (emu_base / "saves" / "dolphin" / "GC" / "CardA.raw").read_bytes() == b"GC_DATA"
    assert (emu_base / "saves" / "dolphin" / "Wii" / "title.bin").read_bytes() == b"WII_DATA"

    # Verify Cemu mlc_path/usr/save and RPCS3 dev_hdd0 savedata
    cemu_save = emu_base / "storage" / "cemu" / "mlc01" / "usr" / "save" / "meta.xml"
    cemu_save.parent.mkdir(parents=True, exist_ok=True)
    cemu_save.write_bytes(b"CEMU")
    assert (emu_base / "saves" / "cemu" / "mlc01" / "usr" / "save" / "meta.xml").read_bytes() == b"CEMU"

    rpcs3_save = emu_base / "storage" / "rpcs3" / "dev_hdd0" / "home" / "00000001" / "savedata" / "PARAM.SFO"
    rpcs3_save.parent.mkdir(parents=True, exist_ok=True)
    rpcs3_save.write_bytes(b"PS3")
    assert (emu_base / "saves" / "rpcs3" / "savedata" / "PARAM.SFO").read_bytes() == b"PS3"

    # Verify Xenia local content_root points directly to Emulation/saves/xenia/content
    xenia_txt = (home / ".local" / "share" / "Xenia" / "xenia-canary.config.toml").read_text(encoding="utf-8")
    assert str(emu_base / "saves" / "xenia" / "content") in xenia_txt

    # Verify saves sync picks up the unified saves onto NAS
    res = sync_saves_for_share(
        lambda _: None,
        cfg,
        cfg["shares"][0],
        local_backup_dir=emu_base / "saves_backups",
        require_mount_check=False,
    )
    assert res["uploaded"] >= 5
    assert (nas_base / "saves" / "eden" / "nand" / "user" / "save" / "00000000" / "slot.bin").is_file()
    assert (nas_base / "saves" / "dolphin" / "GC" / "CardA.raw").is_file()
    assert (nas_base / "saves" / "dolphin" / "Wii" / "title.bin").is_file()


def test_custom_emulator_symlink_unification_and_rom_scan(tmp_path: Path):
    home = tmp_path / "home"
    emu_base = tmp_path / "Emulation"
    native_azahar = home / ".local" / "share" / "azahar-emu" / "sdmc"
    (native_azahar / "Nintendo 3DS").mkdir(parents=True)
    (native_azahar / "Nintendo 3DS" / "zelda3ds.sav").write_bytes(b"3DS_SAVE")

    cfg = {
        "schema_version": 5,
        "roms_path": str(emu_base / "roms"),
        "shares": [],
        "emulators": {},
        "custom_emulators": [],
    }
    spec = upsert_custom_emulator(cfg, {
        "name": "Azahar (3DS)",
        "system": "3ds",
        "saves_native_path": "~/.local/share/azahar-emu/sdmc",
    })
    plugin = get_emulator(spec["id"], cfg)
    assert plugin is not None and plugin.is_custom is True
    assert ".3ds" in plugin.rom_extensions

    link_unified_saves(plugin, cfg, home_override=home)
    assert native_azahar.is_symlink()
    assert (emu_base / "saves" / plugin.id / "Nintendo 3DS" / "zelda3ds.sav").read_bytes() == b"3DS_SAVE"
    assert is_saves_unified(plugin, cfg, home_override=home) is True

    # Verify custom emulator ROM scanning works
    (emu_base / "roms" / "3ds").mkdir(parents=True)
    (emu_base / "roms" / "3ds" / "Ocarina of Time 3D (USA).3ds").write_bytes(b"ROM")
    games = scan_games(cfg)
    assert any(g.emulator_id == plugin.id and g.system == "Nintendo 3DS" for g in games)

    assert remove_custom_emulator(cfg, plugin.id) is True
    assert get_emulator(plugin.id, cfg) is None


def test_smart_steam_collections_preserve_existing_steam_games(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("emunas.services.steam_vdf.save_cfg", lambda _c: None)
    cfg_dir = tmp_path / "userdata" / "1001" / "config"
    cloud_dir = cfg_dir / "cloudstorage"
    cloud_dir.mkdir(parents=True)

    # Pre-existing Steam collections: one static ('Favoritos Deck' with real Steam games), one dynamic (ignored)
    existing_cloud = [
        [
            "user-collections.uc-fav123",
            {
                "key": "user-collections.uc-fav123",
                "timestamp": 1700000000,
                "value": json.dumps({
                    "id": "uc-fav123",
                    "name": "Favoritos Deck",
                    "added": [1091500, 292030],
                    "removed": [],
                }),
                "version": "4",
            },
        ],
        [
            "user-collections.uc-dyn999",
            {
                "key": "user-collections.uc-dyn999",
                "timestamp": 1700000000,
                "value": json.dumps({"id": "uc-dyn999", "name": "Installed", "filterSpec": {"nFormat": 1}}),
                "version": "1",
            },
        ],
    ]
    cloud_file = cloud_dir / "cloud-storage-namespace-1.json"
    cloud_file.write_text(json.dumps(existing_cloud), encoding="utf-8")

    cols = list_steam_collections(cfg_dir)
    assert len(cols) == 1
    assert cols[0]["name"] == "Favoritos Deck"
    assert cols[0]["added"] == [1091500, 292030]

    g1 = GameEntry(
        id="switch2:mkw_nup",
        title="Mario Kart World",
        system="Nintendo Switch 2",
        emulator_id="lichii",
        rom_path="/roms/switch2/mkw.nup",
        launch_cmd="/emulators/Lichii.AppImage",
        launch_args=["/roms/switch2/mkw.nup"],
        included=True,
    )
    g2 = GameEntry(
        id="ps2:gow_iso",
        title="God of War",
        system="PlayStation 2",
        emulator_id="pcsx2",
        rom_path="/roms/ps2/gow.iso",
        launch_cmd="/emulators/PCSX2.AppImage",
        launch_args=["/roms/ps2/gow.iso"],
        included=True,
    )
    cfg = {
        "steam": {
            "use_collections": True,
            "console_collections": {"PlayStation 2": "Clásicos PS2"},
            "game_collections": {"switch2:mkw_nup": "Favoritos Deck"},
        }
    }

    sync_games_to_steam(lambda _: None, [g1, g2], cfg_dir, close_steam=False, use_collections=True, cfg=cfg)
    updated_cols = {c["name"]: c for c in list_steam_collections(cfg_dir)}
    mkw_appid = compute_steam_appid(f'"{g1.launch_cmd}"', g1.title)
    gow_appid = compute_steam_appid(f'"{g2.launch_cmd}"', g2.title)

    # Real Steam games (1091500, 292030) must remain intact alongside mkw_appid!
    assert updated_cols["Favoritos Deck"]["added"] == [1091500, 292030, mkw_appid]
    assert updated_cols["Clásicos PS2"]["added"] == [gow_appid]
    assert updated_cols["Clásicos PS2"]["is_emunas"] is True


def test_dynamic_sync_timer_and_backup_pruning(tmp_path: Path):
    unit_txt = saves_sync_timer_content(15)
    assert "OnUnitActiveSec=15min" in unit_txt

    written = {}

    class FakeRoot:
        def write_file(self, dest, content, mode="0644"):
            written[dest] = content

        def run_ok(self, _args, timeout=120):
            class R:
                returncode = 0
                stdout = ""
                stderr = ""
            return R()

    cfg = {"saves_sync_interval_min": 25, "max_saves_backups": 35, "shares": []}
    assert get_saves_sync_interval(cfg) == 25
    assert get_max_saves_backups(cfg) == 35
    update_saves_sync_timer(FakeRoot(), cfg)
    assert any("OnUnitActiveSec=25min" in txt for txt in written.values())

    # Test backup pruning with 7 and 35 limits
    local_saves = tmp_path / "saves"
    (local_saves / "eden").mkdir(parents=True)
    bdir = tmp_path / "saves_backups"
    bdir.mkdir()
    now = time.time()
    for i in range(12):
        arc = bdir / f"saves_20261127-1200{i:02d}_deck_local_manual.tar.gz"
        arc.write_bytes(b"TAR")
        os.utime(arc, (now + i, now + i))

    cfg["max_saves_backups"] = 7
    removed = prune_backups_to_limit(cfg, local_backup_dir=bdir, require_mounted=False)
    assert removed == 5
    assert len(list_saves_backups(cfg, local_backup_dir=bdir, require_mounted=False)) == 7

    # Higher limit (35) allows creating/keeping more than 20 snapshots
    for i in range(12, 32):
        (local_saves / "eden" / f"slot_{i}.bin").write_bytes(b"DATA")
    cfg["max_saves_backups"] = 35
    create_saves_backup(local_saves, local_backup_dir=bdir, reason="manual", cfg=cfg)
    assert len(list_saves_backups(cfg, local_backup_dir=bdir, require_mounted=False)) == 8


def test_obsidian_v5_dialogs_and_views_headless(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("emunas.config.CONF_FILE", tmp_path / "config.json")
    cfg = {
        "schema_version": 5,
        "nas_ip": "192.168.1.50",
        "smb_user": "",
        "roms_path": str(tmp_path / "Emulation" / "roms"),
        "lang": "es",
        "saves_sync_interval_min": 15,
        "max_saves_backups": 10,
        "shares": [
            {
                "id": "emulation",
                "name": "Emulation",
                "protocol": "nfs",
                "remote": "/volume1/Emulation",
                "subdir": "roms",
                "sync_saves": True,
                "sync_bios": True,
                "sync_media": False,
            }
        ],
        "emulators": {},
        "custom_emulators": [],
        "steam": {"api_key": "", "excluded_games": [], "use_collections": True},
    }
    monkeypatch.setattr("emunas.ui.main_window.load_cfg", lambda: cfg)
    monkeypatch.setattr("emunas.ui.main_window.save_cfg", lambda _c: None)

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    app.setStyleSheet(UNIFIED_QSS)

    win = MainWindow(create_app_icon())
    for idx in range(4):
        win.switch_view(idx)
    assert win.view_saves.spin_interval.value() == 15
    assert win.view_saves.spin_keep.value() == 10

    d_add = AddCustomEmulatorDialog(cfg, win)
    assert d_add.ed_args.text() == '"{rom}"'
    d_add.close()

    eden = get_emulator("eden", cfg)
    d_set = EmulatorSettingsDialog(eden, cfg, False, win.run_async, lambda: None, win)
    d_set.close()

    d_api = SteamGridApiKeyDialog("es", "", win)
    d_api.close()
    win.close()


def _make_profiles_dat(uuid_hex: str) -> bytes:
    """Builds a minimal Yuzu/Eden/Lichii profiles.dat with 1 active profile in slot 0."""
    raw_u = bytes.fromhex(uuid_hex)[::-1]
    buf = bytearray(0x10 + 8 * 0xC8)
    buf[0x10 : 0x10 + 16] = raw_u
    return bytes(buf)


def test_switch_profiles_dat_preserved_and_orphans_reconciled(tmp_path: Path):
    home = tmp_path / "home"
    emu_base = tmp_path / "Emulation"
    cfg = {"schema_version": 5, "roms_path": str(emu_base / "roms"), "shares": [], "emulators": {}, "custom_emulators": []}

    lichii = get_emulator("lichii", cfg)
    assert lichii is not None

    # Scenario A: User ran Lichii natively first; profiles.dat lives in ~/.local/share/lichii/nand/system/
    native_nand = home / ".local" / "share" / "lichii" / "nand"
    prof_rel = Path("system/save/8000000000000010/su/avators/profiles.dat")
    (native_nand / prof_rel).parent.mkdir(parents=True)
    (native_nand / prof_rel).write_bytes(_make_profiles_dat("3F25D14C9755E16E76A085DEE50AF916"))
    orig_save = native_nand / "user/save/0000000000000000/3F25D14C9755E16E76A085DEE50AF916/0100152000022000/save.dat"
    orig_save.parent.mkdir(parents=True)
    orig_save.write_bytes(b"MK8DX")

    apply_emulator_profile(lichii, cfg, profile_override="steam_deck", home_override=home)
    # profiles.dat must have been preserved into storage/lichii/nand/system/... and native_nand linked
    storage_prof = emu_base / "storage" / "lichii" / "nand" / prof_rel
    assert storage_prof.is_file()
    assert native_nand.is_symlink()
    assert (emu_base / "saves" / "lichii" / "nand/user/save/0000000000000000/3F25D14C9755E16E76A085DEE50AF916/0100152000022000/save.dat").read_bytes() == b"MK8DX"

    # Scenario B: Active profiles.dat has valid profile 9203942A... while orphaned 3F25D14C... also exists
    storage_prof.write_bytes(_make_profiles_dat("9203942A08C06338912B48773EB30016"))
    merged = reconcile_switch_save_profiles(lichii, cfg, home_override=home)
    assert merged == 1
    slot_zero = emu_base / "saves" / "lichii" / "nand/user/save/0000000000000000"
    assert not (slot_zero / "3F25D14C9755E16E76A085DEE50AF916").exists()
    assert (slot_zero / "9203942A08C06338912B48773EB30016" / "0100152000022000" / "save.dat").read_bytes() == b"MK8DX"


def test_steam_launch_options_include_fullscreen_and_batch_flags(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("emunas.services.steam_vdf.save_cfg", lambda _c: None)
    emu_base = tmp_path / "Emulation"
    roms = emu_base / "roms"
    (roms / "switch2").mkdir(parents=True)
    (roms / "switch2" / "Mario Kart World.nup").write_bytes(b"NUP")
    (roms / "gc").mkdir(parents=True)
    (roms / "gc" / "Metroid Prime.rvz").write_bytes(b"RVZ")
    (roms / "ps2").mkdir(parents=True)
    (roms / "ps2" / "Shadow.chd").write_bytes(b"CHD")
    (roms / "xbox").mkdir(parents=True)
    (roms / "xbox" / "Halo.xiso").write_bytes(b"XISO")
    (roms / "xbox360").mkdir(parents=True)
    (roms / "xbox360" / "Forza.iso").write_bytes(b"ISO")
    (emu_base / "storage" / "rpcs3" / "dev_hdd0" / "game" / "BLUS12345" / "USRDIR").mkdir(parents=True)
    (emu_base / "storage" / "rpcs3" / "dev_hdd0" / "game" / "BLUS12345" / "USRDIR" / "EBOOT.BIN").write_bytes(b"ELF")

    cfg = {
        "schema_version": 5,
        "roms_path": str(roms),
        "emulators": {},
        "custom_emulators": [],
        "steam": {"excluded_games": [], "use_collections": True},
    }
    games = scan_games(cfg)
    cfg_dir = tmp_path / "userdata" / "1" / "config"
    sync_games_to_steam(lambda _: None, games, cfg_dir, close_steam=False, use_collections=True, cfg=cfg)

    shortcuts = {s["AppName"]: s["LaunchOptions"] for s in parse_shortcuts_vdf((cfg_dir / "shortcuts.vdf").read_bytes())}
    assert shortcuts["Mario Kart World"].startswith("-f -g ")
    assert shortcuts["Metroid Prime"].startswith("-b -e ")
    assert shortcuts["Shadow"].startswith("-batch -fullscreen ")
    assert shortcuts["Halo"].startswith("-full-screen -dvd_path ")
    assert shortcuts["Forza"].startswith("--fullscreen=true ")
    assert "--no-gui " in shortcuts["BLUS12345"] and "USRDIR/EBOOT.BIN" in shortcuts["BLUS12345"]


def test_installed_emulators_added_to_steam_with_desktop_mouse_input(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("emunas.services.steam_vdf.save_cfg", lambda _c: None)
    emu_base = tmp_path / "Emulation"
    emus_dir = emu_base / "emulators"
    emus_dir.mkdir(parents=True)
    eden_app = emus_dir / "Eden.AppImage"
    eden_app.write_bytes(b"APPIMAGE")

    steam_root = tmp_path / "Steam"
    ctrl_base = steam_root / "controller_base"
    ctrl_base.mkdir(parents=True)
    (ctrl_base / "desktop_neptune.vdf").write_text('"controller_mappings"\n{\n\t"title"\t\t"Desktop"\n}\n', encoding="utf-8")

    cfg_dir = steam_root / "userdata" / "1001" / "config"
    cfg_dir.mkdir(parents=True)
    existing_ctrl_file = steam_root / "steamapps" / "common" / "Steam Controller Configs" / "1001" / "config" / "configset_controller_neptune.vdf"
    existing_ctrl_file.parent.mkdir(parents=True)
    existing_ctrl_file.write_text('"controller_config"\n{\n\t"1091500"\n\t{\n\t\t"template"\t\t"gamepad_fps.vdf"\n\t}\n}\n', encoding="utf-8")

    cfg = {
        "schema_version": 5,
        "roms_path": str(emu_base / "roms"),
        "emulators": {},
        "custom_emulators": [],
        "steam": {"excluded_games": [], "use_collections": True, "include_emulators": True},
    }
    games = scan_games(cfg)
    emu_games = [g for g in games if g.emulator_id == "eden" and g.desktop_input]
    assert len(emu_games) == 1
    assert emu_games[0].title == "Eden"
    assert emu_games[0].launch_args == []

    res = sync_games_to_steam(lambda _: None, games, cfg_dir, close_steam=False, use_collections=True, cfg=cfg)
    assert res["desktop_input_apps"] == 1
    assert (ctrl_base / "templates" / "emunas_desktop_neptune.vdf").is_file()

    parsed_ctrl = parse_text_vdf(existing_ctrl_file.read_text(encoding="utf-8"))
    cc = parsed_ctrl["controller_config"]
    assert cc["1091500"]["template"] == "gamepad_fps.vdf"  # Existing user game config preserved
    eden_appid = str(compute_steam_appid(f'"{eden_app}"', "Eden"))
    assert cc[eden_appid]["template"] == "emunas_desktop_neptune.vdf"
    assert cc["eden"]["template"] == "emunas_desktop_neptune.vdf"


