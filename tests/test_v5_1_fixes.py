"""Regression tests for EmuNAS v5.1 fixes (GitHub ETag cache, Steam dedup/removal/cache, API key persistence, SteamOS auto-repair, multi-machine save profiles)."""
import io
import json
import os
import urllib.error
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtWidgets

from emunas.config import get_steamgriddb_api_key, load_cfg, save_cfg, set_steamgriddb_api_key
from emunas.emulators import get_emulator
from emunas.models import GameEntry
from emunas.services.artwork import load_cached_games, save_cached_games, scan_games
from emunas.services.github_client import fetch_github_json
from emunas.services.mounts import ENSURE_SCRIPT_CONTENT, ENSURE_TIMER_CONTENT, ENSURE_UNIT_CONTENT
from emunas.services.saves import sync_saves_for_share
from emunas.services.steam_vdf import (
    compute_steam_appid,
    get_synced_steam_appids,
    list_steam_collections,
    parse_shortcuts_vdf,
    remove_games_from_steam,
    serialize_shortcuts_vdf,
    sync_games_to_steam,
)
from emunas.services.storage import reconcile_rpcs3_profiles, reconcile_switch_save_profiles
from emunas.services.updater import check_for_updates
from emunas.ui.view_steam import SteamGridApiKeyDialog, SteamView


def test_github_client_ttl_etag_304_and_rate_limit(tmp_path: Path, monkeypatch):
    cache_file = tmp_path / "github_cache.json"
    url = "https://api.github.com/repos/example/repo/releases/latest"
    calls = {"count": 0, "headers": []}

    class FakeResp:
        def __init__(self, body: bytes, etag: str):
            self._body = body
            self.headers = {"ETag": etag}

        def read(self):
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen_200(req, timeout=8.0):
        calls["count"] += 1
        calls["headers"].append(dict(req.header_items()))
        return FakeResp(json.dumps({"tag_name": "v5.1.0", "assets": []}).encode("utf-8"), '"etag-1"')

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen_200)
    d1 = fetch_github_json(url, ttl_sec=600.0, cache_file=cache_file)
    assert d1["tag_name"] == "v5.1.0"
    assert calls["count"] == 1

    # Second call within TTL must hit local cache with zero network requests
    d2 = fetch_github_json(url, ttl_sec=600.0, cache_file=cache_file)
    assert d2["tag_name"] == "v5.1.0"
    assert calls["count"] == 1

    # Expired TTL sends If-None-Match; 304 Not Modified refreshes TTL and returns cached data
    def fake_urlopen_304(req, timeout=8.0):
        calls["count"] += 1
        calls["headers"].append(dict(req.header_items()))
        raise urllib.error.HTTPError(url, 304, "Not Modified", {}, io.BytesIO(b""))

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen_304)
    d3 = fetch_github_json(url, ttl_sec=0.0, cache_file=cache_file)
    assert d3["tag_name"] == "v5.1.0"
    assert calls["count"] == 2
    assert calls["headers"][-1].get("If-none-match") == '"etag-1"'

    # Rate limit on uncached URL raises clear error with reset info
    uncached_url = "https://api.github.com/repos/other/repo/releases/latest"

    def fake_urlopen_403(req, timeout=8.0):
        hdrs = {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "9999999999"}
        raise urllib.error.HTTPError(uncached_url, 403, "rate limit exceeded", hdrs, io.BytesIO(b""))

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen_403)
    try:
        fetch_github_json(uncached_url, ttl_sec=600.0, cache_file=cache_file)
        assert False, "Expected rate-limit RuntimeError"
    except RuntimeError as e:
        assert "rate limit" in str(e).lower()


def test_updater_only_hits_raw_fallback_on_api_failure(monkeypatch):
    fetched = []

    def fake_fetch_json(url, **kwargs):
        fetched.append(("api", url))
        return {"tag_name": "v5.2.0", "body": "Notes", "assets": []}

    def fake_get_bytes(url, timeout=8.0, headers=None):
        fetched.append(("raw", url))
        return b'VERSION = "5.2.0"\n'

    monkeypatch.setattr("emunas.services.updater.fetch_github_json", fake_fetch_json)
    monkeypatch.setattr("emunas.services.updater._http_get_bytes", fake_get_bytes)

    info = check_for_updates(use_cache=True)
    assert info["latest"] == "5.2.0"
    assert [k for k, _ in fetched] == ["api"]

    # When API fails, raw __init__.py fallback is used
    fetched.clear()

    def fake_fail(url, **kwargs):
        fetched.append(("api", url))
        raise RuntimeError("boom")

    monkeypatch.setattr("emunas.services.updater.fetch_github_json", fake_fail)
    info2 = check_for_updates(use_cache=True)
    assert info2["latest"] == "5.2.0"
    assert [k for k, _ in fetched] == ["api", "raw"]

    # Silent startup check must use ttl_sec=0.0 with ETag caching enabled
    from emunas.services.updater import _check_updates_silent

    seen_kwargs = {}

    def fake_check(**kwargs):
        seen_kwargs.update(kwargs)
        return {"available": False, "latest": "5.1.2"}

    monkeypatch.setattr("emunas.services.updater.check_for_updates", fake_check)
    _check_updates_silent()
    assert seen_kwargs["ttl_sec"] == 0.0
    assert seen_kwargs["use_cache"] is True


def test_config_backup_recovery_and_steamgriddb_key_nas_sync(tmp_path: Path, monkeypatch):
    conf = tmp_path / "config.json"
    key_file = tmp_path / "steamgriddb_api_key"
    nas_base = tmp_path / "mounts" / "NAS" / "Emulation"
    nas_base.mkdir(parents=True)

    monkeypatch.setattr("emunas.config.MOUNT_BASE", tmp_path / "mounts" / "NAS")
    monkeypatch.setattr("emunas.config.SGDB_KEY_FILE", key_file)

    cfg = {
        "schema_version": 5,
        "nas_ip": "192.168.1.50",
        "shares": [{"id": "Emulation", "name": "Emulation", "protocol": "nfs", "remote": "/vol/Emu", "subdir": "roms", "sync_media": True}],
        "steam": {"api_key": "", "excluded_games": [], "managed_appids": []},
    }
    set_steamgriddb_api_key(cfg, "SGDB_SECRET_123", key_file=key_file, conf_file=conf, sync_nas=True)
    assert key_file.read_text(encoding="utf-8") == "SGDB_SECRET_123"
    assert (nas_base / "downloaded_media" / "steamgrid" / ".sgdb_key").read_text(encoding="utf-8") == "SGDB_SECRET_123"

    # Second save creates config.json.bak
    cfg["nas_ip"] = "192.168.1.51"
    save_cfg(cfg, conf_file=conf)
    assert (tmp_path / "config.json.bak").is_file()

    # Corrupt config.json -> load_cfg recovers from .bak AND retains API key
    conf.write_text("{corrupt json", encoding="utf-8")
    recovered = load_cfg(conf_file=conf, key_file=key_file)
    assert recovered["steam"]["api_key"] == "SGDB_SECRET_123"
    assert recovered["nas_ip"] == "192.168.1.50"
    assert (tmp_path / "config.json.corrupt").is_file()

    # Simulate second machine with empty local config & empty local key file -> auto-recovers from NAS
    key_file.unlink()
    cfg_machine2 = {
        "schema_version": 5,
        "shares": [{"id": "Emulation", "name": "Emulation", "protocol": "nfs", "remote": "/vol/Emu", "subdir": "roms", "sync_media": True}],
        "steam": {"api_key": ""},
    }
    assert get_steamgriddb_api_key(cfg_machine2, key_file=key_file, allow_nas=True) == "SGDB_SECRET_123"
    assert key_file.read_text(encoding="utf-8") == "SGDB_SECRET_123"


def test_steam_vdf_no_duplicates_even_when_steam_strips_tags_and_supports_delete(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("emunas.services.steam_vdf.save_cfg", lambda _c: None)
    cfg_dir = tmp_path / "userdata" / "1001" / "config"
    cloud_dir = cfg_dir / "cloudstorage"
    grid_dir = cfg_dir / "grid"
    cloud_dir.mkdir(parents=True)
    grid_dir.mkdir(parents=True)

    user_shortcut = {
        "appid": -999999,
        "AppName": "Native User Game",
        "Exe": '"/usr/bin/native"',
        "StartDir": '"/usr/bin"',
        "tags": {"0": "Favorites"},
    }
    g1 = GameEntry(
        id="switch:zelda",
        title="Zelda TOTK",
        system="Nintendo Switch",
        emulator_id="eden",
        rom_path="/roms/switch/zelda.nsp",
        launch_cmd=str(tmp_path / "emulators" / "Eden.AppImage"),
        launch_args=["-f", "-g", "/roms/switch/zelda.nsp"],
        included=True,
    )
    g2 = GameEntry(
        id="ps2:gow",
        title="God of War",
        system="PlayStation 2",
        emulator_id="pcsx2",
        rom_path="/roms/ps2/gow.chd",
        launch_cmd=str(tmp_path / "emulators" / "PCSX2.AppImage"),
        launch_args=["-batch", "/roms/ps2/gow.chd"],
        included=True,
    )

    # Pre-seed legacy duplicates where Steam stripped tags or changed key casing to "Tags"
    aid1 = compute_steam_appid(f'"{g1.launch_cmd}"', g1.title)
    dup1 = {
        "AppID": aid1 - 0x100000000,
        "AppName": "Zelda TOTK",
        "Exe": f'"{g1.launch_cmd}"',
        "StartDir": f'"{tmp_path / "emulators"}"',
        "Tags": {"0": "Nintendo Switch"},  # No "EmuNAS" tag anymore!
    }
    dup2 = {
        "appid": aid1 - 0x100000000,
        "AppName": "Zelda TOTK",
        "Exe": f'"{g1.launch_cmd}"',
        "StartDir": f'"{tmp_path / "emulators"}"',
        "tags": {},  # Tags completely wiped by Steam!
    }
    (cfg_dir / "shortcuts.vdf").write_bytes(serialize_shortcuts_vdf([user_shortcut, dup1, dup2]))

    cfg = {
        "roms_path": str(tmp_path / "roms"),
        "steam": {"use_collections": True, "excluded_games": [], "managed_appids": []},
    }
    # First sync collapses both duplicates and preserves user shortcut
    res1 = sync_games_to_steam(lambda _: None, [g1, g2], cfg_dir, close_steam=False, use_collections=True, cfg=cfg)
    assert res1["synced"] == 2
    assert res1["preserved"] == 1
    assert res1["removed_old"] == 2

    # Second sync produces identical count (zero duplicates)
    res2 = sync_games_to_steam(lambda _: None, [g1, g2], cfg_dir, close_steam=False, use_collections=True, cfg=cfg)
    assert res2["synced"] == 2
    parsed = parse_shortcuts_vdf((cfg_dir / "shortcuts.vdf").read_bytes())
    assert len(parsed) == 3
    assert parsed[0]["AppName"] == "Native User Game"

    # Drop artwork and confirm remove_games_from_steam cleans VDF, grid, and collections
    (grid_dir / f"{aid1}p.png").write_bytes(b"IMG")
    (grid_dir / f"{aid1}_hero.png").write_bytes(b"HERO")
    assert aid1 in get_synced_steam_appids(cfg_dir)

    rem = remove_games_from_steam(lambda _: None, {aid1}, cfg_dir, close_steam=False, cfg=cfg)
    assert rem["removed"] == 1
    assert rem["artwork_removed"] == 2
    assert aid1 not in get_synced_steam_appids(cfg_dir)
    assert not (grid_dir / f"{aid1}p.png").exists()
    cols = {c["name"]: c for c in list_steam_collections(cfg_dir)}
    assert "Nintendo Switch" not in cols  # Empty EmuNAS collection removed cleanly
    assert "PlayStation 2" in cols


def test_steam_library_cache_and_bulk_collection_ui(tmp_path: Path, monkeypatch):
    cache_file = tmp_path / "steam_library_cache.json"
    monkeypatch.setattr("emunas.services.artwork.STEAM_LIBRARY_CACHE_FILE", cache_file)
    monkeypatch.setattr("emunas.ui.view_steam.save_cfg", lambda _c: None)
    monkeypatch.setattr("emunas.ui.view_steam.find_steam_userdata_configs", lambda: [])
    monkeypatch.setattr("emunas.ui.view_steam.list_steam_collections", lambda: [{"name": "Favoritos", "added": [1091500]}])
    monkeypatch.setattr("emunas.ui.view_steam.get_synced_steam_appids", lambda: set())
    monkeypatch.setattr("emunas.config.SGDB_KEY_FILE", tmp_path / "sgdb_key")

    g1 = GameEntry(id="switch:a", title="Alpha", system="Nintendo Switch", emulator_id="eden", rom_path="/r/a.nsp", launch_cmd="/e/Eden.AppImage")
    g2 = GameEntry(id="switch:b", title="Beta", system="Nintendo Switch", emulator_id="eden", rom_path="/r/b.nsp", launch_cmd="/e/Eden.AppImage")
    g3 = GameEntry(id="ps2:c", title="Gamma", system="PlayStation 2", emulator_id="pcsx2", rom_path="/r/c.chd", launch_cmd="/e/PCSX2.AppImage")
    stamp = save_cached_games([g1, g2, g3], cache_file=cache_file)
    assert stamp

    cfg = {
        "lang": "es",
        "roms_path": str(tmp_path / "roms"),
        "steam": {
            "api_key": "KEY123",
            "excluded_games": [],
            "use_collections": True,
            "include_emulators": True,
            "console_collections": {},
            "game_collections": {},
            "last_sync": "2026-12-19 20:00:00",
        },
    }
    loaded, last_scan = load_cached_games(cfg, cache_file=cache_file)
    assert len(loaded) == 3
    assert last_scan == stamp

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    view = SteamView(lambda: cfg, lambda title, fn, on_done=None: on_done(fn(lambda _m: None)) if on_done else fn(lambda _m: None))
    view.on_activated()
    assert len(view._games) == 3
    assert "2026-12-19 20:00:00" in view.pill_last_sync.text()

    # Select g1 and g3 across different systems and bulk-assign "Favoritos"
    view._selected_ids = {"switch:a", "ps2:c"}
    view._refresh_collection_combo()
    fav_idx = view.cb_collection.findData("Favoritos")
    assert fav_idx >= 0
    view.cb_collection.setCurrentIndex(fav_idx)
    view._on_apply_collection_filter()
    assert cfg["steam"]["game_collections"]["switch:a"] == "Favoritos"
    assert cfg["steam"]["game_collections"]["ps2:c"] == "Favoritos"
    assert "switch:b" not in cfg["steam"]["game_collections"]

    # Blank save on API key dialog does not wipe existing key
    dlg = SteamGridApiKeyDialog("es", "KEY123", view)
    dlg.ed_key.setText("")
    dlg._save_key()
    assert dlg.clear_requested is False
    dlg.close()
    view.close()
    _ = app


def test_scan_games_supports_flatpak_launch_cmd(tmp_path: Path, monkeypatch):
    roms = tmp_path / "Emulation" / "roms"
    (roms / "gc").mkdir(parents=True)
    (roms / "gc" / "Sunshine.rvz").write_bytes(b"RVZ")
    cfg = {
        "roms_path": str(roms),
        "emulators": {"dolphin": {"install_mode": "flatpak"}},
        "custom_emulators": [],
        "steam": {"excluded_games": [], "use_collections": True, "include_emulators": False},
    }
    monkeypatch.setattr("emunas.services.artwork.is_emulator_installed", lambda p, c: (True, "flatpak") if p.id == "dolphin" else (False, "none"))
    monkeypatch.setattr("emunas.services.artwork.get_emulator_executable", lambda p, c: None)

    games = scan_games(cfg)
    assert len(games) == 1
    assert games[0].launch_cmd == "flatpak"
    assert games[0].launch_args[:3] == ["run", "org.DolphinEmu.dolphin-emu", "-b"]
    assert games[0].steam_appid == compute_steam_appid('"flatpak"', "Sunshine")


def test_steamos_auto_repair_timer_and_script():
    assert "RemainAfterExit=no" in ENSURE_UNIT_CONTENT
    assert "OnBootSec=30s" in ENSURE_TIMER_CONTENT
    assert "OnUnitActiveSec=2min" in ENSURE_TIMER_CONTENT
    assert "jupiter" in ENSURE_SCRIPT_CONTENT
    assert "reset-failed" in ENSURE_SCRIPT_CONTENT
    assert "/etc/nas-roms/units" in ENSURE_SCRIPT_CONTENT
    assert "db.lck" in ENSURE_SCRIPT_CONTENT
    assert "EMUNAS_VERIFY_CMD" in ENSURE_SCRIPT_CONTENT


def _make_profiles_dat(uuid_hex: str) -> bytes:
    raw_u = bytes.fromhex(uuid_hex)[::-1]
    buf = bytearray(0x10 + 8 * 0xC8)
    buf[0x10 : 0x10 + 16] = raw_u
    return bytes(buf)


def test_switch_profiles_multimachine_no_pingpong(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    local_emu = tmp_path / "Emulation"
    local_saves = local_emu / "saves"
    nas_base = tmp_path / "nas"
    nas_saves = nas_base / "saves"
    bdir = tmp_path / "backups"
    local_saves.mkdir(parents=True)
    nas_saves.mkdir(parents=True)
    (nas_base / "saves_backups").mkdir(parents=True)

    monkeypatch.setattr("emunas.services.saves._saves_nas_dir", lambda _s: nas_saves)
    monkeypatch.setattr("emunas.services.saves._saves_nas_backups_dir", lambda _s: nas_base / "saves_backups")

    cfg = {
        "schema_version": 5,
        "roms_path": str(local_emu / "roms"),
        "shares": [{"id": "emu", "name": "Emulation", "sync_saves": True}],
        "emulators": {},
        "custom_emulators": [],
    }
    eden = get_emulator("eden", cfg)
    uuid_a = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    uuid_b = "BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"
    prof_rel = Path("eden/nand/system/save/8000000000000010/su/avators/profiles.dat")

    # Machine A pushed saves + profiles.dat with UUID_A to NAS
    (nas_saves / prof_rel).parent.mkdir(parents=True)
    (nas_saves / prof_rel).write_bytes(_make_profiles_dat(uuid_a))
    save_a = nas_saves / f"eden/nand/user/save/0000000000000000/{uuid_a}/0100152000022000/save.dat"
    save_a.parent.mkdir(parents=True)
    save_a.write_bytes(b"FROM_MACHINE_A")

    # Machine B already created a DIFFERENT local UUID_B save (without profiles.dat yet -> or with its own profiles.dat)
    save_b = local_saves / f"eden/nand/user/save/0000000000000000/{uuid_b}/01007EF00011E000/totk.sav"
    save_b.parent.mkdir(parents=True)
    save_b.write_bytes(b"FROM_MACHINE_B")

    # Sync 1: reconciles UUID_B into UUID_A (from NAS profiles.dat) and deletes UUID_B on BOTH local & NAS
    sync_saves_for_share(
        lambda _: None,
        cfg,
        cfg["shares"][0],
        local_saves_override=local_saves,
        local_backup_dir=bdir,
        require_mount_check=False,
    )
    slot_loc = local_saves / "eden/nand/user/save/0000000000000000"
    slot_nas = nas_saves / "eden/nand/user/save/0000000000000000"
    assert not (slot_loc / uuid_b).exists()
    assert not (slot_nas / uuid_b).exists()
    assert (slot_loc / uuid_a / "0100152000022000/save.dat").read_bytes() == b"FROM_MACHINE_A"
    assert (slot_loc / uuid_a / "01007EF00011E000/totk.sav").read_bytes() == b"FROM_MACHINE_B"
    assert (slot_nas / uuid_a / "01007EF00011E000/totk.sav").read_bytes() == b"FROM_MACHINE_B"
    assert (local_saves / prof_rel).is_file()

    # Sync 2: completely clean (0 up, 0 down — no ping-pong!)
    res2 = sync_saves_for_share(
        lambda _: None,
        cfg,
        cfg["shares"][0],
        local_saves_override=local_saves,
        local_backup_dir=bdir,
        require_mount_check=False,
    )
    assert res2["uploaded"] == 0
    assert res2["downloaded"] == 0

    # Virgin machine with ONLY a save folder and NO profiles.dat anywhere -> generates valid profiles.dat
    virgin_home = tmp_path / "virgin_home"
    virgin_saves = tmp_path / "virgin_saves"
    v_save = virgin_saves / f"eden/nand/user/save/0000000000000000/{uuid_a}/0100/data.bin"
    v_save.parent.mkdir(parents=True)
    v_save.write_bytes(b"V")
    reconcile_switch_save_profiles(eden, cfg, home_override=virgin_home, local_saves_override=virgin_saves)
    assert (virgin_saves / prof_rel).is_file()

    # RPCS3 secondary user savedata merges and symlinks to unified savedata
    rpcs3_u2 = home / ".config/rpcs3/dev_hdd0/home/00000002/savedata/BLUS"
    rpcs3_u2.mkdir(parents=True)
    (rpcs3_u2 / "PARAM.SFO").write_bytes(b"PS3_U2")
    reconcile_rpcs3_profiles(cfg, home_override=home, local_saves_override=local_saves)
    assert (home / ".config/rpcs3/dev_hdd0/home/00000002/savedata").is_symlink()
    assert (local_saves / "rpcs3/savedata/BLUS/PARAM.SFO").read_bytes() == b"PS3_U2"
