"""BIOS / Keys verification (dual check: NAS bios/ + emulator native dir) and auto-provisioning."""
import os
import shutil
import zipfile
from pathlib import Path
from typing import Optional

from ..config import bios_dir
from ..emulators.base import EmulatorPlugin
from ..system import HOME, sh


def _eden_native_ok(home: Path, label: str) -> bool:
    if "prod.keys" in label.lower():
        return (home / ".local" / "share" / "eden" / "keys" / "prod.keys").is_file()
    if "firmware" in label.lower():
        reg = home / ".local" / "share" / "eden" / "nand" / "system" / "Contents" / "registered"
        return reg.is_dir() and any(reg.glob("*.nca"))
    return False


def _rpcs3_native_ok(home: Path) -> bool:
    vsh = home / ".config" / "rpcs3" / "dev_flash" / "vsh"
    return vsh.is_dir() and any(vsh.iterdir())


def verify_bios(
    plugin: EmulatorPlugin,
    bios_root: Optional[Path] = None,
    home_override: Optional[Path] = None,
) -> dict:
    """Checks BIOS/Keys requirements in both ~/Emulation/bios/ and emulator's native directory."""
    root = bios_root or bios_dir()
    home = home_override or HOME
    if not plugin.bios_requirements:
        return {"status": "optional", "found": [], "missing": [], "missing_optional": []}

    found: list[str] = []
    missing_req: list[str] = []
    missing_opt: list[str] = []

    for req in plugin.bios_requirements:
        search_dir = root / req.subdir
        matched = False
        if search_dir.is_dir():
            for pat in req.patterns:
                if any(search_dir.glob(pat)):
                    matched = True
                    break
        if not matched and plugin.id == "eden":
            matched = _eden_native_ok(home, req.label)
        elif not matched and plugin.id == "rpcs3":
            matched = _rpcs3_native_ok(home)

        if matched:
            found.append(req.label)
        elif req.required:
            missing_req.append(req.label)
        else:
            missing_opt.append(req.label)

    if missing_req:
        status = "missing"
    elif found:
        status = "ok"
    else:
        status = "optional"

    return {"status": status, "found": found, "missing": missing_req, "missing_optional": missing_opt}


def _provision_eden_firmware(fw_src_dir: Path, home: Path) -> int:
    """Copies .nca files or extracts firmware .zip from bios/switch/firmware/ into Eden's registered NAND."""
    if not fw_src_dir.is_dir():
        return 0
    reg_dir = home / ".local" / "share" / "eden" / "nand" / "system" / "Contents" / "registered"
    reg_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    for nca in fw_src_dir.glob("*.nca"):
        dst = reg_dir / nca.name
        if not dst.exists():
            shutil.copy2(str(nca), str(dst))
            count += 1
    for zf_path in fw_src_dir.glob("*.zip"):
        try:
            with zipfile.ZipFile(zf_path, "r") as zf:
                for name in zf.namelist():
                    if name.lower().endswith(".nca") and not name.endswith("/"):
                        out = reg_dir / Path(name).name
                        if not out.exists():
                            with zf.open(name) as src_f, open(out, "wb") as dst_f:
                                shutil.copyfileobj(src_f, dst_f)
                            count += 1
        except (zipfile.BadZipFile, OSError):
            pass
    return count


def provision_bios(
    plugin: EmulatorPlugin,
    bios_root: Optional[Path] = None,
    home_override: Optional[Path] = None,
    exe_path: Optional[Path] = None,
) -> int:
    """Links/installs BIOS/Keys/Firmware between ~/Emulation/bios/ and emulator's internal directory."""
    if not plugin.bios_requirements or not plugin.bios_target_relpath:
        return 0
    root = bios_root or bios_dir()
    home = home_override or HOME
    target_base = home / plugin.bios_target_relpath
    linked = 0

    for req in plugin.bios_requirements:
        src_dir = root / req.subdir
        if plugin.id == "eden" and "firmware" in req.label.lower():
            linked += _provision_eden_firmware(src_dir, home)
            continue

        if plugin.id == "rpcs3" and "PS3UPDAT.PUP" in req.patterns:
            pup = src_dir / "PS3UPDAT.PUP"
            if pup.is_file() and not _rpcs3_native_ok(home) and exe_path and exe_path.is_file():
                sh([str(exe_path), "--installfw", str(pup)], timeout=180)
            continue

        dst_dir = target_base / (req.target_subdir or "")
        dst_dir.mkdir(parents=True, exist_ok=True)

        # If user already placed prod.keys inside Eden, copy back to bios/switch/keys/ to centralize
        if plugin.id == "eden" and "prod.keys" in req.patterns:
            native_keys = dst_dir / "prod.keys"
            central_keys = src_dir / "prod.keys"
            if native_keys.is_file() and not native_keys.is_symlink() and not central_keys.exists():
                src_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(str(native_keys), str(central_keys))

        if not src_dir.is_dir():
            continue
        for pat in req.patterns:
            for src_file in src_dir.glob(pat):
                if not src_file.is_file():
                    continue
                dst_link = dst_dir / src_file.name
                if dst_link.is_symlink() and os.readlink(dst_link) == str(src_file):
                    continue
                if dst_link.is_symlink() or dst_link.exists():
                    continue
                os.symlink(str(src_file), str(dst_link))
                linked += 1
    return linked
