"""Eden (Nintendo Switch 1) emulator plugin."""
from pathlib import Path
from typing import Any, Optional

from .base import BiosRequirement, EmulatorPlugin


class EdenPlugin(EmulatorPlugin):
    def __init__(self):
        super().__init__(
            id="eden",
            name="Eden (Switch 1)",
            systems=["switch"],
            rom_extensions=[".nsp", ".xci", ".nca", ".nro", ".nsz", ".xcz"],
            appimage_filename="Eden.AppImage",
            github_repo="eden-emulator/Releases",
            asset_patterns=["amd64", "x86_64", "AppImage"],
            supports_custom_appimage=True,
            launch_args_template='-f -g "{rom}"',
            config_format="qt_ini",
            config_relpath=".config/eden/qt-config.ini",
            saves_subpath="nand/user/save",
            native_saves_relpaths=[".local/share/eden/nand/user/save"],
            native_saves_map=[
                (".local/share/eden/nand/user/save", "nand/user/save"),
                (
                    ".local/share/eden/nand/system/save/8000000000000010/su/avators",
                    "nand/system/save/8000000000000010/su/avators",
                ),
            ],
            heavy_storage_name="nand",
            heavy_storage_native_relpath=".local/share/eden/nand",
            storage_saves_relpath="user/save",
            bios_requirements=[
                BiosRequirement("prod.keys", "switch/keys", ["prod.keys"], required=True, target_subdir="keys"),
                BiosRequirement("Switch Firmware", "switch/firmware", ["*.nca", "*.zip"], required=False),
            ],
            bios_target_relpath=".local/share/eden",
        )

    def build_profile_patch(
        self, profile: str, roms_dir: Path, bios_dir: Path, saves_dir: Path, storage_dir: Optional[Path] = None
    ) -> dict[str, Any]:
        is_deck = profile == "steam_deck"
        nand_dir = str((storage_dir / "nand") if storage_dir else (saves_dir / "nand"))
        sdmc_dir = str(storage_dir / "sdmc") if storage_dir else str(saves_dir / "sdmc")
        switch_roms = str(roms_dir / "switch")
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
                "Paths\\gamedirs\\1\\path": switch_roms,
                "Paths\\gamedirs\\1\\path\\default": "false",
                "Paths\\gamedirs\\1\\deep_scan": "true",
                "Paths\\gamedirs\\1\\deep_scan\\default": "false",
                "Paths\\romsPath": switch_roms,
                "fullscreen": "true",
                "fullscreen\\default": "false",
            },
            "Controls": {
                "player_0_connected": "true",
                "player_0_connected\\default": "false",
                "player_0_type": "0",
            },
            "System": {
                "current_user": "0",
                "current_user\\default": "false",
            },
        }
