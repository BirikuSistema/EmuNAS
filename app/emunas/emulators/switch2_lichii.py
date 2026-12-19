"""Lichii (Nintendo Switch 2) emulator plugin."""
from pathlib import Path
from typing import Any, Optional

from .base import BiosRequirement, EmulatorPlugin


class LichiiPlugin(EmulatorPlugin):
    def __init__(self):
        super().__init__(
            id="lichii",
            name="Lichii (Switch 2)",
            systems=["switch2"],
            rom_extensions=[".nup", ".nsp", ".xci", ".nsz", ".xcz"],
            appimage_filename="Lichii.AppImage",
            github_repo="",
            asset_patterns=["x86_64", "AppImage"],
            supports_custom_appimage=True,
            launch_args_template='-f -g "{rom}"',
            config_format="qt_ini",
            config_relpath=".config/lichii/qt-config.ini",
            saves_subpath="nand/user/save",
            native_saves_relpaths=[".local/share/lichii/nand/user/save"],
            native_saves_map=[
                (".local/share/lichii/nand/user/save", "nand/user/save"),
                (
                    ".local/share/lichii/nand/system/save/8000000000000010/su/avators",
                    "nand/system/save/8000000000000010/su/avators",
                ),
            ],
            heavy_storage_name="nand",
            heavy_storage_native_relpath=".local/share/lichii/nand",
            storage_saves_relpath="user/save",
            bios_requirements=[
                BiosRequirement("prod.keys (Switch 1 opt.)", "switch2/keys", ["prod.keys"], required=False, target_subdir="keys"),
            ],
            bios_target_relpath=".local/share/lichii",
        )

    def build_profile_patch(
        self, profile: str, roms_dir: Path, bios_dir: Path, saves_dir: Path, storage_dir: Optional[Path] = None
    ) -> dict[str, Any]:
        is_deck = profile == "steam_deck"
        nand_dir = str((storage_dir / "nand") if storage_dir else (saves_dir / "nand"))
        sdmc_dir = str(storage_dir / "sdmc") if storage_dir else str(saves_dir / "sdmc")
        sw2_roms = str(roms_dir / "switch2")
        return {
            "Renderer": {
                "backend": "1",
                "backend\\default": "false",
                "resolution_setup": "2" if is_deck else "4",
                "resolution_setup\\default": "false",
                "fullscreen_mode": "1",
                "fullscreen_mode\\default": "false",
            },
            "Data%20Storage": {
                "nand_directory": nand_dir,
                "nand_directory\\default": "false",
                "sdmc_directory": sdmc_dir,
                "sdmc_directory\\default": "false",
            },
            "UI": {
                "Paths\\gamedirs\\size": "1",
                "Paths\\gamedirs\\1\\path": sw2_roms,
                "Paths\\gamedirs\\1\\path\\default": "false",
                "Paths\\gamedirs\\1\\deep_scan": "true",
                "Paths\\gamedirs\\1\\deep_scan\\default": "false",
                "Paths\\romsPath": sw2_roms,
                "fullscreen": "true",
                "fullscreen\\default": "false",
            },
            "Controls": {
                "player_0_connected": "true",
                "player_0_connected\\default": "false",
            },
            "System": {
                "current_user": "0",
                "current_user\\default": "false",
            },
        }
