"""Regression tests for EmuNAS v4.1 improvements."""
import json
import zipfile
from pathlib import Path

from emunas.config import DEFAULT_BIOS_SUBDIRS
from emunas.emulators import get_emulator
from emunas.models import GameEntry
from emunas.services.artwork import scan_games
from emunas.services.bios import provision_bios, verify_bios
from emunas.services.config_merger import apply_emulator_profile
from emunas.services.emulator_manager import is_emulator_installed, uninstall_emulator
from emunas.services.mounts import ensure_bios_subfolders
from emunas.services.steam_vdf import parse_shortcuts_vdf, sync_games_to_steam


def test_ensure_bios_subfolders_creates_all(tmp_path: Path):
    b = tmp_path / "bios"
    ensure_bios_subfolders(b)
    for sub in DEFAULT_BIOS_SUBDIRS:
        assert (b / sub).is_dir()


def test_lichii_nup_scan_and_optional_bios(tmp_path: Path):
    roms = tmp_path / "Emulation" / "roms"
    sw2_game_dir = roms / "switch2" / "Mario Kart World"
    sw2_game_dir.mkdir(parents=True)
    (sw2_game_dir / "mkw.nup").write_bytes(b"NUP")

    cfg = {"roms_path": str(roms), "emulators": {}, "steam": {"excluded_games": []}}
    games = scan_games(cfg)
    assert any(g.emulator_id == "lichii" and g.title == "mkw" for g in games)

    lichii = get_emulator("lichii")
    assert verify_bios(lichii, tmp_path / "Emulation" / "bios")["status"] == "optional"


def test_eden_dual_bios_and_zip_firmware(tmp_path: Path):
    home = tmp_path / "home"
    b_root = tmp_path / "bios"
    eden = get_emulator("eden")

    # 1. Native prod.keys + firmware installed inside Eden should be detected
    native_keys = home / ".local" / "share" / "eden" / "keys" / "prod.keys"
    native_keys.parent.mkdir(parents=True)
    native_keys.write_bytes(b"KEYS")
    reg = home / ".local" / "share" / "eden" / "nand" / "system" / "Contents" / "registered"
    reg.mkdir(parents=True)
    (reg / "0001.nca").write_bytes(b"NCA")

    st = verify_bios(eden, b_root, home_override=home)
    assert st["status"] == "ok"

    # 2. provision_bios copies native prod.keys back to bios/switch/keys/ and extracts .zip firmware
    fw_zip_dir = b_root / "switch" / "firmware"
    fw_zip_dir.mkdir(parents=True)
    with zipfile.ZipFile(fw_zip_dir / "fw.zip", "w") as zf:
        zf.writestr("0002.nca", b"NCA2")

    provision_bios(eden, b_root, home_override=home)
    assert (b_root / "switch" / "keys" / "prod.keys").is_file()
    assert (reg / "0002.nca").is_file()


def test_emulator_installed_ignores_unmanaged_flatpak_and_uninstalls(tmp_path: Path, monkeypatch):
    emu_dir = tmp_path / "emulators"
    emu_dir.mkdir()
    monkeypatch.setattr("emunas.services.emulator_manager.emulators_dir", lambda _c=None: emu_dir)
    monkeypatch.setattr("emunas.services.emulator_manager.save_cfg", lambda _c: None)

    dolphin = get_emulator("dolphin")
    cfg = {"emulators": {}}
    # Even if system Flatpak is present, should NOT be marked installed unless managed
    installed, mode = is_emulator_installed(dolphin, cfg, flatpak_set={"org.DolphinEmu.dolphin-emu"})
    assert installed is False
    assert mode == "none"

    # Managed AppImage is detected and can be uninstalled
    app_p = emu_dir / dolphin.appimage_filename
    app_p.write_bytes(b"APP")
    installed, mode = is_emulator_installed(dolphin, cfg)
    assert installed is True and mode == "appimage"

    uninstall_emulator(dolphin, cfg)
    assert not app_p.exists()
    assert is_emulator_installed(dolphin, cfg)[0] is False


def test_apply_profile_writes_qt_default_false_and_links_saves(tmp_path: Path):
    home = tmp_path / "home"
    emu_base = tmp_path / "Emulation"
    cfg = {"roms_path": str(emu_base / "roms"), "shares": [], "emulators": {}}

    eden = get_emulator("eden")
    cfg_file = apply_emulator_profile(eden, cfg, profile_override="steam_deck", home_override=home)
    txt = cfg_file.read_text(encoding="utf-8")
    assert "Paths\\gamedirs\\1\\path=" in txt
    assert "Paths\\gamedirs\\1\\path\\default=false" in txt
    assert "[Data%20Storage]" in txt
    assert "nand_directory\\default=false" in txt
    assert (home / ".local" / "share" / "eden" / "nand" / "user" / "save").is_symlink()
    assert (emu_base / "storage" / "eden" / "nand" / "user" / "save").is_symlink()

    pcsx2 = get_emulator("pcsx2")
    p2_file = apply_emulator_profile(pcsx2, cfg, profile_override="steam_deck", home_override=home)
    assert "RecursivePaths=" in p2_file.read_text(encoding="utf-8")


def test_steam_collections_toggle(tmp_path: Path):
    cfg_dir = tmp_path / "userdata" / "1" / "config"
    game = GameEntry(
        id="switch2:mkw",
        title="Mario Kart World",
        system="Nintendo Switch 2",
        emulator_id="lichii",
        rom_path="/roms/switch2/mkw.nup",
        launch_cmd="/emulators/Lichii.AppImage",
        launch_args=["/roms/switch2/mkw.nup"],
        included=True,
    )

    # With collections enabled
    sync_games_to_steam(lambda _: None, [game], cfg_dir, close_steam=False, use_collections=True)
    cloud_file = cfg_dir / "cloudstorage" / "cloud-storage-namespace-1.json"
    assert cloud_file.is_file()
    cloud_data = json.loads(cloud_file.read_text(encoding="utf-8"))
    assert any("emunas-nintendo_switch_2" in str(item[0]) for item in cloud_data)

    # With collections disabled
    sync_games_to_steam(lambda _: None, [game], cfg_dir, close_steam=False, use_collections=False)
    parsed = parse_shortcuts_vdf((cfg_dir / "shortcuts.vdf").read_bytes())
    assert list(parsed[0]["tags"].values()) == ["EmuNAS"]
