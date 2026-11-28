"""DuckStation (PlayStation 1) emulator plugin."""
from pathlib import Path
from typing import Any, Optional

from .base import BiosRequirement, EmulatorPlugin


class DuckStationPlugin(EmulatorPlugin):
    def __init__(self):
        super().__init__(
            id="duckstation",
            name="DuckStation (PS1)",
            systems=["psx"],
            rom_extensions=[".chd", ".cue", ".pbp", ".iso", ".bin", ".m3u"],
            appimage_filename="DuckStation.AppImage",
            github_repo="stenzek/duckstation",
            asset_patterns=["x64", "AppImage"],
            flatpak_id="org.duckstation.DuckStation",
            launch_args_template='-batch -fullscreen "{rom}"',
            config_format="ini",
            config_relpath=".config/duckstation/settings.ini",
            alt_config_relpath=".local/share/duckstation/settings.ini",
            saves_subpath="memcards",
            native_saves_relpaths=[".local/share/duckstation/memcards", ".config/duckstation/memcards"],
            native_saves_map=[
                (".local/share/duckstation/memcards", "memcards"),
                (".config/duckstation/memcards", "memcards"),
            ],
            bios_requirements=[
                BiosRequirement("PS1 BIOS (scph1001/5501)", "psx", ["scph*.bin", "SCPH*.BIN", "*.bin"], required=True),
            ],
            bios_target_relpath=".config/duckstation/bios",
        )

    def build_profile_patch(
        self, profile: str, roms_dir: Path, bios_dir: Path, saves_dir: Path, storage_dir: Optional[Path] = None
    ) -> dict[str, Any]:
        is_deck = profile == "steam_deck"
        return {
            "Main": {
                "StartFullscreen": "true",
            },
            "GPU": {
                "Renderer": "Vulkan",
                "ResolutionScale": "3" if is_deck else "5",
            },
            "BIOS": {
                "SearchDirectory": str(bios_dir / "psx"),
            },
            "Folders": {
                "SaveStates": str(saves_dir / "savestates"),
            },
            "MemoryCards": {
                "Directory": str(saves_dir / "memcards"),
            },
            "GameList": {
                "RecursivePaths": str(roms_dir / "psx"),
            },
        }
