"""shadPS4 (PlayStation 4) emulator plugin."""
from pathlib import Path
from typing import Any, Optional

from .base import BiosRequirement, EmulatorPlugin


class ShadPS4Plugin(EmulatorPlugin):
    def __init__(self):
        super().__init__(
            id="shadps4",
            name="shadPS4 (PS4)",
            systems=["ps4"],
            rom_extensions=[".pkg", ".bin"],
            appimage_filename="shadPS4.AppImage",
            github_repo="shadps4-emu/shadPS4",
            asset_patterns=["linux-qt", "AppImage"],
            launch_args_template='--fullscreen true "{rom}"',
            config_format="toml",
            config_relpath=".local/share/shadPS4/config.toml",
            alt_config_relpath=".config/shadPS4/config.toml",
            saves_subpath="savedata",
            native_saves_relpaths=[".local/share/shadPS4/user/savedata", ".config/shadPS4/user/savedata"],
            native_saves_map=[
                (".local/share/shadPS4/user/savedata", "savedata"),
                (".config/shadPS4/user/savedata", "savedata"),
            ],
            heavy_storage_name="games",
            heavy_storage_native_relpath=".local/share/shadPS4/games",
            bios_requirements=[
                BiosRequirement("sys_modules (libSce*)", "ps4/sys_modules", ["libSce*.sprx", "*.sprx"], required=True),
            ],
            bios_target_relpath=".local/share/shadPS4/user/sys_modules",
        )

    def build_profile_patch(
        self, profile: str, roms_dir: Path, bios_dir: Path, saves_dir: Path, storage_dir: Optional[Path] = None
    ) -> dict[str, Any]:
        is_deck = profile == "steam_deck"
        games_dir = str((storage_dir / "games") if storage_dir else (roms_dir / "ps4"))
        return {
            "General": {
                "Fullscreen": True,
                "isPS4Pro": not is_deck,
            },
            "GUI": {
                "installDir": games_dir,
                "addonInstallDir": str(storage_dir / "dlc") if storage_dir else games_dir,
                "saveDataPath": str(saves_dir / "savedata"),
            },
            "GPU": {
                "screenWidth": 1280 if is_deck else 1920,
                "screenHeight": 800 if is_deck else 1080,
            },
        }
