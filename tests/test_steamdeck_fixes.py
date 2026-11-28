"""Regression tests for Steam Deck real-world feedback fixes."""
from pathlib import Path

from emunas.config import (
    MAX_SAVES_BACKUPS,
    emulators_dir,
    list_emulation_storage_locations,
    read_emudeck_settings_roms_path,
    resolve_writable_roms_path,
)
from emunas.services.emulator_manager import _normalize_github_repo
from emunas.services.mounts import DEFAULT_EMUNAS_SYSTEMS, ensure_nas_roms_structure, get_status, prepare_emulation_workspace


def test_max_saves_backups_is_20():
    assert MAX_SAVES_BACKUPS == 20


def test_emulators_dir_never_uses_forbidden_run_media_deck():
    cfg = {"roms_path": "/run/media/deck/roms"}
    out = emulators_dir(cfg)
    assert str(out).endswith("Emulation/emulators")
    assert not str(out).startswith("/run/media/deck")


def test_read_emudeck_settings_ignores_forbidden_or_unexpanded(tmp_path: Path):
    sf = tmp_path / "settings.sh"
    sf.write_text('emulationPath="/run/media/deck"\nromsPath="${emulationPath}/roms"\n', encoding="utf-8")
    assert read_emudeck_settings_roms_path([sf]) is None

    sf2 = tmp_path / "settings2.sh"
    valid_emu = tmp_path / "SDCard" / "Emulation"
    (valid_emu / "roms").mkdir(parents=True)
    sf2.write_text(f'emulationPath="{valid_emu}"\nromsPath="${{emulationPath}}/roms"\n', encoding="utf-8")
    assert read_emudeck_settings_roms_path([sf2]) == str(valid_emu / "roms")


def test_empty_nas_share_creates_roms_and_default_systems(tmp_path: Path, monkeypatch):
    nas_mp = tmp_path / "nas_mount"
    nas_mp.mkdir()
    monkeypatch.setattr("emunas.services.mounts.share_source_dir", lambda _s: nas_mp / "roms")

    share = {"id": "test", "name": "Test", "subdir": "roms"}
    created = ensure_nas_roms_structure(lambda _: None, share)
    assert (nas_mp / "roms").is_dir()
    for sys_name in DEFAULT_EMUNAS_SYSTEMS:
        assert sys_name in created
        assert (nas_mp / "roms" / sys_name).is_dir()


def test_prepare_emulation_workspace_backup_and_clean(tmp_path: Path):
    emu = tmp_path / "Emulation"
    (emu / "roms" / "ps2").mkdir(parents=True)
    (emu / "roms" / "ps2" / "game.iso").write_bytes(b"ISO")
    cfg = {"roms_path": str(emu / "roms"), "links": []}

    # Backup fresh
    prepare_emulation_workspace(lambda _: None, cfg, init_mode="backup_fresh")
    backups = list(tmp_path.glob("Emulation_backup_*"))
    assert len(backups) == 1
    assert (backups[0] / "roms" / "ps2" / "game.iso").is_file()
    assert (emu / "roms").is_dir()
    assert not (emu / "roms" / "ps2" / "game.iso").exists()

    # Clean fresh
    (emu / "bios").mkdir(parents=True)
    (emu / "bios" / "old.bin").write_bytes(b"BIOS")
    prepare_emulation_workspace(lambda _: None, cfg, init_mode="clean_fresh")
    assert not (emu / "bios").exists()
    assert (emu / "roms").is_dir()


def test_normalize_github_repo_urls():
    assert _normalize_github_repo("https://github.com/eden-emulator/Releases") == "eden-emulator/Releases"
    assert _normalize_github_repo("eden-emulator/Releases") == "eden-emulator/Releases"
    assert _normalize_github_repo("https://example.com/custom.AppImage") is None


def test_resolve_writable_roms_path_recovers_from_ejected_sd(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("emunas.config.detect_roms_path", lambda: str(tmp_path / "Emulation" / "roms"))
    cfg = {"roms_path": "/run/media/deck/SD256/Emulation/roms"}
    resolved = resolve_writable_roms_path(cfg)
    assert resolved == str(tmp_path / "Emulation" / "roms")
    assert cfg["roms_path"] == resolved


def test_get_status_nas_none_when_no_shares():
    cfg = {"nas_ip": "192.168.1.50", "shares": []}
    st = get_status(lambda _: None, cfg)
    assert st["nas"] is None


def test_list_emulation_storage_locations_includes_home_and_sd(tmp_path: Path):
    fake_media = tmp_path / "media_deck"
    sd = fake_media / "SD512"
    sd.mkdir(parents=True)
    locs = list_emulation_storage_locations(media_roots=[fake_media])
    paths = [p for _lbl, p in locs]
    assert any(p.endswith("Emulation") for p in paths)
    assert str(sd / "Emulation") in paths


def test_apply_config_empty_nas_creates_all_dirs_and_symlinks(tmp_path: Path, monkeypatch):
    """End-to-end test simulating a fresh Steam Deck + brand-new empty NAS share."""
    import os
    from emunas.services.mounts import apply_config

    local_emu = tmp_path / "Emulation"
    nas_mp = tmp_path / "mounts" / "NAS" / "Emulation"
    nas_mp.mkdir(parents=True)

    class FakeRoot:
        def run(self, args, timeout=120):
            class R:
                returncode = 0
                stdout = ""
                stderr = ""
            return R()

        def run_ok(self, args, timeout=120):
            return self.run(args, timeout)

        def write_file(self, dest, content, mode="0644"):
            pass

    monkeypatch.setattr("emunas.config.MOUNT_BASE", tmp_path / "mounts" / "NAS")
    monkeypatch.setattr("emunas.services.mounts.MOUNT_BASE", tmp_path / "mounts" / "NAS")
    monkeypatch.setattr("emunas.services.mounts.ensure_deps", lambda *a, **kw: None)
    monkeypatch.setattr("emunas.services.mounts.is_net_mounted", lambda p, force_refresh=False: os.path.abspath(str(p)) == os.path.abspath(str(nas_mp)))
    monkeypatch.setattr("emunas.services.saves.is_net_mounted", lambda p, force_refresh=False: os.path.abspath(str(p)) == os.path.abspath(str(nas_mp)))
    monkeypatch.setattr("emunas.services.mounts.sync_dolphin_places", lambda *a, **kw: None)
    monkeypatch.setattr("emunas.config.save_cfg", lambda *a, **kw: None)

    cfg = {
        "schema_version": 5,
        "nas_ip": "192.168.1.50",
        "smb_user": "",
        "roms_path": str(local_emu / "roms"),
        "shares": [
            {
                "id": "Emulation",
                "name": "Emulation",
                "protocol": "nfs",
                "remote": "/volume1/EmuNAS_Test",
                "subdir": "roms",
                "sync_saves": True,
                "sync_bios": True,
                "sync_media": True,
            }
        ],
        "links": [],
        "installed_units": [],
    }

    res = apply_config(lambda _: None, FakeRoot(), cfg, init_mode="clean_fresh")
    assert res["results"] == [("Emulation", True)]
    assert res["errors"] == []

    # NAS side: roms (+ 11 console dirs), bios, downloaded_media, saves, saves_backups
    assert (nas_mp / "roms").is_dir()
    for sys_name in DEFAULT_EMUNAS_SYSTEMS:
        assert (nas_mp / "roms" / sys_name).is_dir()
    assert (nas_mp / "bios").is_dir()
    assert (nas_mp / "downloaded_media").is_dir()
    assert (nas_mp / "saves").is_dir()
    assert (nas_mp / "saves_backups").is_dir()

    # Local Steam Deck side: symlinks + local dirs
    assert (local_emu / "roms").is_symlink()
    assert os.readlink(local_emu / "roms") == str(nas_mp / "roms")
    assert (local_emu / "bios").is_symlink()
    assert os.readlink(local_emu / "bios") == str(nas_mp / "bios")
    assert (local_emu / "downloaded_media").is_symlink()
    assert os.readlink(local_emu / "downloaded_media") == str(nas_mp / "downloaded_media")
    assert (local_emu / "saves").is_dir() and not (local_emu / "saves").is_symlink()
    assert (local_emu / "saves_backups").is_dir() and not (local_emu / "saves_backups").is_symlink()
    assert (local_emu / "emulators").is_dir()
    assert (local_emu / "storage").is_dir()
