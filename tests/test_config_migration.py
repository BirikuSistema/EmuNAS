"""Tests for v3.4.1 -> v4.0 configuration migration and atomic save/load."""
import json
from pathlib import Path

from emunas.config import load_cfg, migrate_config, save_cfg


def test_migrate_v3_4_1_config_preserves_data():
    legacy = {
        "nas_ip": "192.168.1.50",
        "steam_ip": "192.168.1.77",
        "smb_user": "deck",
        "smb_password_saved": True,
        "roms_path": "/home/deck/Emulation/roms",
        "lang": "es",
        "shares": [
            {
                "id": "Emulation",
                "name": "Emulation",
                "protocol": "nfs",
                "remote": "/volume1/Emulation",
                "subdir": "roms",
                "mode": "systems",
                "systems": ["switch", "ps2"],
                "offline_roms": True,
                "sync_saves": True,
                "sync_bios": True,
                "sync_media": True,
                "vers": "4.2",
            }
        ],
        "links": [{"link": "/home/deck/Emulation/roms/ps2", "target": "/home/deck/mounts/NAS/Emulation/roms/ps2"}],
        "installed_units": ["home-deck-mounts-NAS-Emulation.automount"],
    }

    migrated = migrate_config(legacy)
    assert migrated["schema_version"] == 5
    assert migrated["nas_ip"] == "192.168.1.50"
    assert migrated["smb_user"] == "deck"
    assert migrated["roms_path"] == "/home/deck/Emulation/roms"
    assert len(migrated["shares"]) == 1
    sh = migrated["shares"][0]
    assert "offline_roms" not in sh
    assert sh["sync_saves"] is True
    assert sh["vers"] == "4.2"
    assert migrated["links"] == legacy["links"]
    assert migrated["installed_units"] == legacy["installed_units"]
    assert "emulators" in migrated
    assert "custom_emulators" in migrated
    assert "steam" in migrated


def test_save_and_load_cfg_roundtrip(tmp_path: Path):
    cfg_file = tmp_path / "config.json"
    cfg = migrate_config({"nas_ip": "10.0.0.5", "lang": "en"})
    save_cfg(cfg, conf_file=cfg_file)
    assert cfg_file.is_file()
    raw = json.loads(cfg_file.read_text(encoding="utf-8"))
    assert raw["schema_version"] == 5
    loaded = load_cfg(conf_file=cfg_file)
    assert loaded["nas_ip"] == "10.0.0.5"
    assert loaded["lang"] == "en"
