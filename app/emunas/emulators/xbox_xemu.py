"""xemu (Original Xbox) emulator plugin."""
from pathlib import Path
from typing import Any, Optional

from .base import BiosRequirement, EmulatorPlugin


class XemuPlugin(EmulatorPlugin):
    def __init__(self):
        super().__init__(
            id="xemu",
            name="xemu (Xbox)",
            systems=["xbox"],
            rom_extensions=[".xiso", ".iso"],
            appimage_filename="xemu.AppImage",
            github_repo="xemu-project/xemu",
            asset_patterns=["x86_64", "AppImage"],
            flatpak_id="app.xemu.xemu",
            launch_args_template='-full-screen -dvd_path "{rom}"',
            config_format="toml",
            config_relpath=".local/share/xemu/xemu/xemu.toml",
            saves_subpath="eeprom.bin",
            native_saves_relpaths=[".local/share/xemu/xemu/eeprom.bin"],
            native_saves_map=[(".local/share/xemu/xemu/eeprom.bin", "eeprom.bin")],
            heavy_storage_name="xbox_hdd.qcow2",
            heavy_storage_native_relpath=".local/share/xemu/xemu/xbox_hdd.qcow2",
            heavy_storage_is_file=True,
            bios_requirements=[
                BiosRequirement("mcpx_1.0.bin", "xbox", ["mcpx_1.0.bin", "mcpx*.bin"], required=True),
                BiosRequirement("Xbox Flash ROM", "xbox", ["Complex_*.bin", "xbox_*.bin", "*.bin"], required=True),
            ],
            bios_target_relpath=".local/share/xemu/xemu",
        )

    def build_profile_patch(
        self, profile: str, roms_dir: Path, bios_dir: Path, saves_dir: Path, storage_dir: Optional[Path] = None
    ) -> dict[str, Any]:
        is_deck = profile == "steam_deck"
        hdd = str((storage_dir / "xbox_hdd.qcow2") if storage_dir else (saves_dir / "xbox_hdd.qcow2"))
        return {
            "display": {
                "renderer": "VULKAN",
                "window": {
                    "fullscreen_on_startup": True,
                    "surface_scale": 1 if is_deck else 2,
                },
            },
            "sys": {
                "files": {
                    "eeprom_path": str(saves_dir / "eeprom.bin"),
                    "hdd_path": hdd,
                    "bootrom_path": str(bios_dir / "xbox" / "mcpx_1.0.bin"),
                }
            },
        }
