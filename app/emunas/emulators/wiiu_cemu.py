"""Cemu (Nintendo Wii U) emulator plugin."""
from pathlib import Path
from typing import Any, Optional

from .base import BiosRequirement, EmulatorPlugin


class CemuPlugin(EmulatorPlugin):
    def __init__(self):
        super().__init__(
            id="cemu",
            name="Cemu (Wii U)",
            systems=["wiiu"],
            rom_extensions=[".wua", ".wux", ".wud", ".rpx"],
            appimage_filename="Cemu.AppImage",
            github_repo="cemu-project/Cemu",
            asset_patterns=["x86_64", "AppImage"],
            flatpak_id="info.cemu.Cemu",
            launch_args_template='-f -g "{rom}"',
            config_format="xml",
            config_relpath=".config/Cemu/settings.xml",
            saves_subpath="mlc01/usr/save",
            native_saves_relpaths=[".local/share/Cemu/mlc01/usr/save"],
            native_saves_map=[(".local/share/Cemu/mlc01/usr/save", "mlc01/usr/save")],
            heavy_storage_name="mlc01",
            heavy_storage_native_relpath=".local/share/Cemu/mlc01",
            storage_saves_relpath="usr/save",
            bios_requirements=[
                BiosRequirement("Wii U keys.txt", "wiiu", ["keys.txt"], required=False),
            ],
            bios_target_relpath=".local/share/Cemu",
        )

    def build_profile_patch(
        self, profile: str, roms_dir: Path, bios_dir: Path, saves_dir: Path, storage_dir: Optional[Path] = None
    ) -> dict[str, Any]:
        is_deck = profile == "steam_deck"
        mlc = str((storage_dir / "mlc01") if storage_dir else (saves_dir / "mlc01"))
        return {
            "fullscreen": "true",
            "Graphic": {
                "api": "1",  # Vulkan
                "UpscaleFilter": "1" if is_deck else "2",
            },
            "mlc_path": mlc,
            "GamePaths": {
                "Entry": str(roms_dir / "wiiu"),
            },
        }
