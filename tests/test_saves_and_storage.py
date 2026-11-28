"""Tests for unified saves linking, hybrid heavy storage (Local <-> NAS), and fast saves sync."""
import os
import time
from pathlib import Path

from emunas.emulators import get_emulator
from emunas.services.saves import list_saves_backups, sync_saves_for_share
from emunas.services.storage import link_unified_saves, switch_heavy_storage


def test_link_unified_saves_migrates_existing(tmp_path: Path):
    home = tmp_path / "home"
    emu_base = tmp_path / "Emulation"
    cfg = {"roms_path": str(emu_base / "roms"), "shares": [], "emulators": {}}

    pcsx2 = get_emulator("pcsx2")
    native_mc = home / pcsx2.native_saves_relpaths[0]
    native_mc.mkdir(parents=True)
    (native_mc / "Mcd001.ps2").write_bytes(b"PS2SAVE")

    target = link_unified_saves(pcsx2, cfg, home_override=home)
    assert target.is_dir()
    assert (target / "Mcd001.ps2").read_bytes() == b"PS2SAVE"
    assert native_mc.is_symlink()
    assert os.readlink(native_mc) == str(target)


def test_switch_heavy_storage_keeps_saves_local(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    emu_base = tmp_path / "Emulation"
    nas_mount = tmp_path / "nas_share"
    (nas_mount / "roms").mkdir(parents=True)

    monkeypatch.setattr("emunas.services.storage._find_nas_storage_base", lambda _cfg: nas_mount / "storage")
    monkeypatch.setattr("emunas.services.storage.save_cfg", lambda _cfg: None)

    cfg = {
        "roms_path": str(emu_base / "roms"),
        "shares": [{"id": "Emulation", "name": "Emulation"}],
        "emulators": {},
    }

    rpcs3 = get_emulator("rpcs3")
    native_hdd = home / rpcs3.heavy_storage_native_relpath
    (native_hdd / "game" / "BLUS12345").mkdir(parents=True)
    (native_hdd / "game" / "BLUS12345" / "EBOOT.BIN").write_bytes(b"GAME")

    # Switch to NAS
    dst_nas = switch_heavy_storage(lambda _: None, rpcs3, cfg, "nas", home_override=home)
    assert dst_nas == nas_mount / "storage" / "rpcs3" / "dev_hdd0"
    assert (dst_nas / "game" / "BLUS12345" / "EBOOT.BIN").is_file()
    assert native_hdd.is_symlink()
    assert cfg["emulators"]["rpcs3"]["storage_location"] == "nas"

    # Saves must remain on local disk
    local_saves = emu_base / "saves" / "rpcs3" / "savedata"
    assert local_saves.is_dir()
    assert not local_saves.is_symlink()


def test_fast_sync_saves_and_qcow2_exclusion(tmp_path: Path, monkeypatch):
    local_saves = tmp_path / "local_saves"
    nas_base = tmp_path / "nas"
    bdir = tmp_path / "backups"
    local_saves.mkdir(parents=True)
    (nas_base / "saves").mkdir(parents=True)

    monkeypatch.setattr("emunas.services.saves._saves_nas_dir", lambda _s: nas_base / "saves")
    monkeypatch.setattr("emunas.services.saves._saves_nas_backups_dir", lambda _s: nas_base / "saves_backups")

    # Create local save + xemu qcow2 (which must be ignored)
    (local_saves / "pcsx2").mkdir()
    f1 = local_saves / "pcsx2" / "slot1.ps2"
    f1.write_bytes(b"DATA123")
    (local_saves / "xbox_hdd.qcow2").write_bytes(b"HUGE_QCOW2")

    cfg = {"roms_path": str(tmp_path / "roms"), "shares": []}
    share = {"id": "emu", "name": "Emulation", "sync_saves": True}

    res1 = sync_saves_for_share(
        lambda _: None,
        cfg,
        share,
        direction="auto",
        local_saves_override=local_saves,
        local_backup_dir=bdir,
        require_mount_check=False,
    )
    assert res1["uploaded"] == 1
    assert (nas_base / "saves" / "pcsx2" / "slot1.ps2").is_file()
    assert not (nas_base / "saves" / "xbox_hdd.qcow2").exists()

    # Second sync with matching mtime/size should upload 0 & download 0
    st = f1.stat()
    os.utime(nas_base / "saves" / "pcsx2" / "slot1.ps2", (st.st_atime, st.st_mtime))
    res2 = sync_saves_for_share(
        lambda _: None,
        cfg,
        share,
        direction="auto",
        local_saves_override=local_saves,
        local_backup_dir=bdir,
        require_mount_check=False,
    )
    assert res2["uploaded"] == 0
    assert res2["downloaded"] == 0

    baks = list_saves_backups(cfg, local_backup_dir=bdir, require_mounted=False)
    assert len(baks) >= 1
