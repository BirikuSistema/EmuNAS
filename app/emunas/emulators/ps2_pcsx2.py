"""PCSX2 (PlayStation 2) emulator plugin."""
from pathlib import Path
from typing import Any, Optional

from .base import BiosRequirement, EmulatorPlugin


class PCSX2Plugin(EmulatorPlugin):
    def __init__(self):
        super().__init__(
            id="pcsx2",
            name="PCSX2 (PS2)",
            systems=["ps2"],
            rom_extensions=[".chd", ".iso", ".cso", ".gz", ".bin"],
            appimage_filename="PCSX2.AppImage",
            github_repo="PCSX2/pcsx2",
            asset_patterns=["linux", "Qt", "AppImage"],
            flatpak_id="net.pcsx2.PCSX2",
            launch_args_template='-batch -fullscreen "{rom}"',
            config_format="ini",
            config_relpath=".config/PCSX2/inis/PCSX2.ini",
            saves_subpath="memcards",
            native_saves_relpaths=[".config/PCSX2/memcards", ".local/share/PCSX2/memcards"],
            native_saves_map=[
                (".config/PCSX2/memcards", "memcards"),
                (".local/share/PCSX2/memcards", "memcards"),
            ],
            bios_requirements=[
                BiosRequirement("PS2 BIOS (*.bin)", "ps2", ["*.bin", "*.BIN", "scph*.bin"], required=True),
            ],
            bios_target_relpath=".config/PCSX2/bios",
        )

    def build_profile_patch(
        self, profile: str, roms_dir: Path, bios_dir: Path, saves_dir: Path, storage_dir: Optional[Path] = None
    ) -> dict[str, Any]:
        is_deck = profile == "steam_deck"
        return {
            "EmuCore/GS": {
                "Renderer": "14",  # Vulkan
                "upscale_multiplier": "2" if is_deck else "4",
            },
            "UI": {
                "StartFullscreen": "true",
            },
            "Folders": {
                "Bios": str(bios_dir / "ps2"),
                "MemoryCards": str(saves_dir / "memcards"),
                "Savestates": str(saves_dir / "sstates"),
            },
            "MemoryCards": {
                "Slot1_Enabled": "true",
                "Slot1_Filename": "Mcd001.ps2",
            },
            "GameList": {
                "RecursivePaths": str(roms_dir / "ps2"),
            },
        }
