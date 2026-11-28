"""Dolphin (Nintendo GameCube / Wii) emulator plugin."""
from pathlib import Path
from typing import Any, Optional

from .base import BiosRequirement, EmulatorPlugin


class DolphinPlugin(EmulatorPlugin):
    def __init__(self):
        super().__init__(
            id="dolphin",
            name="Dolphin (GC / Wii)",
            systems=["gc", "gamecube", "wii"],
            rom_extensions=[".rvz", ".iso", ".gcz", ".wbfs", ".ciso", ".elf", ".dol"],
            appimage_filename="Dolphin.AppImage",
            github_repo="pkgforge-dev/Dolphin-emu-AppImage",
            asset_patterns=["x86_64", "AppImage"],
            flatpak_id="org.DolphinEmu.dolphin-emu",
            launch_args_template='-b -e "{rom}"',
            config_format="ini",
            config_relpath=".config/dolphin-emu/Dolphin.ini",
            saves_subpath="GC",
            native_saves_relpaths=[".local/share/dolphin-emu/GC", ".local/share/dolphin-emu/Wii"],
            native_saves_map=[
                (".local/share/dolphin-emu/GC", "GC"),
                (".local/share/dolphin-emu/Wii", "Wii"),
            ],
            bios_requirements=[
                BiosRequirement("GameCube IPL (optional)", "gc", ["IPL.bin"], required=False),
            ],
            bios_target_relpath=".local/share/dolphin-emu/GC",
        )

    def build_profile_patch(
        self, profile: str, roms_dir: Path, bios_dir: Path, saves_dir: Path, storage_dir: Optional[Path] = None
    ) -> dict[str, Any]:
        is_deck = profile == "steam_deck"
        return {
            "Core": {
                "GFXBackend": "Vulkan",
                "NANDRootPath": str(saves_dir / "Wii"),
                "GCIFolderAPath": str(saves_dir / "GC"),
                "WiiSDCardPath": str(saves_dir / "Wii" / "sd.raw"),
            },
            "Display": {
                "Fullscreen": "True",
                "FullscreenDisplayRes": "1280x800" if is_deck else "1920x1080",
            },
            "General": {
                "ISOPath0": str(roms_dir / "gc"),
                "ISOPath1": str(roms_dir / "wii"),
                "ISOPaths": "2",
            },
        }
