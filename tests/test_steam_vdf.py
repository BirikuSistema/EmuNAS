"""Tests for pure-Python binary shortcuts.vdf round-trip, CRC32 AppID, and grid artwork linking."""
from pathlib import Path

from emunas.models import GameEntry
from emunas.services.steam_vdf import (
    compute_steam_appid,
    parse_shortcuts_vdf,
    serialize_shortcuts_vdf,
    sync_games_to_steam,
)


def test_shortcuts_vdf_roundtrip_preserves_user_entries(tmp_path: Path):
    cfg_dir = tmp_path / "userdata" / "123456" / "config"
    cfg_dir.mkdir(parents=True)
    vdf_path = cfg_dir / "shortcuts.vdf"

    user_shortcut = {
        "appid": -123456789,
        "AppName": "My Custom PC Game",
        "Exe": '"/home/deck/Games/custom.sh"',
        "StartDir": '"/home/deck/Games"',
        "IsHidden": 0,
        "AllowDesktopConfig": 1,
        "tags": {"0": "Favorites"},
    }
    vdf_path.write_bytes(serialize_shortcuts_vdf([user_shortcut]))

    art_src = tmp_path / "art"
    art_src.mkdir()
    (art_src / "grid_p.png").write_bytes(b"PNG_PORTRAIT")
    (art_src / "hero.png").write_bytes(b"PNG_HERO")

    game = GameEntry(
        id="switch:zelda",
        title="The Legend of Zelda",
        system="Nintendo Switch",
        emulator_id="eden",
        rom_path="/home/deck/Emulation/roms/switch/zelda.nsp",
        launch_cmd="/home/deck/Emulation/emulators/Eden.AppImage",
        launch_args=["/home/deck/Emulation/roms/switch/zelda.nsp"],
        included=True,
        grid_p=str(art_src / "grid_p.png"),
        hero=str(art_src / "hero.png"),
    )

    res = sync_games_to_steam(lambda _: None, [game], cfg_dir, close_steam=False)
    assert res["synced"] == 1
    assert res["preserved"] == 1
    assert res["artwork_files"] == 2
    assert (cfg_dir / "shortcuts.vdf.emunas.bak").is_file()

    parsed = parse_shortcuts_vdf(vdf_path.read_bytes())
    assert len(parsed) == 2
    assert parsed[0]["AppName"] == "My Custom PC Game"
    assert parsed[1]["AppName"] == "The Legend of Zelda"
    assert parsed[1]["tags"]["1"] == "EmuNAS"

    expected_appid = compute_steam_appid(f'"{game.launch_cmd}"', game.title)
    assert expected_appid >= 0x80000000
    assert (cfg_dir / "grid" / f"{expected_appid}p.png").read_bytes() == b"PNG_PORTRAIT"
    assert (cfg_dir / "grid" / f"{expected_appid}_hero.png").read_bytes() == b"PNG_HERO"
