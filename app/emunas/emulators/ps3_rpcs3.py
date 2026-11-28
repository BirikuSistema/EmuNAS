"""RPCS3 (PlayStation 3) emulator plugin."""
from pathlib import Path
from typing import Any, Optional

from .base import BiosRequirement, EmulatorPlugin


class RPCS3Plugin(EmulatorPlugin):
    def __init__(self):
        super().__init__(
            id="rpcs3",
            name="RPCS3 (PS3)",
            systems=["ps3"],
            rom_extensions=[".iso", ".pkg", ".desktop"],
            appimage_filename="RPCS3.AppImage",
            github_repo="RPCS3/rpcs3-binaries-linux",
            asset_patterns=["linux64", "AppImage"],
            flatpak_id="net.rpcs3.RPCS3",
            launch_args_template='--no-gui "{rom}"',
            config_format="yml",
            config_relpath=".config/rpcs3/config.yml",
            extra_config_relpath=".config/rpcs3/vfs.yml",
            saves_subpath="savedata",
            native_saves_relpaths=[".config/rpcs3/dev_hdd0/home/00000001/savedata"],
            native_saves_map=[(".config/rpcs3/dev_hdd0/home/00000001/savedata", "savedata")],
            heavy_storage_name="dev_hdd0",
            heavy_storage_native_relpath=".config/rpcs3/dev_hdd0",
            storage_saves_relpath="home/00000001/savedata",
            bios_requirements=[
                BiosRequirement("PS3UPDAT.PUP", "ps3", ["PS3UPDAT.PUP"], required=True),
            ],
            bios_target_relpath=".config/rpcs3",
        )

    def build_profile_patch(
        self, profile: str, roms_dir: Path, bios_dir: Path, saves_dir: Path, storage_dir: Optional[Path] = None
    ) -> dict[str, Any]:
        is_deck = profile == "steam_deck"
        return {
            "Video": {
                "Renderer": "Vulkan",
                "Resolution": "1280x720" if is_deck else "1920x1080",
                "Resolution Scale": 100 if is_deck else 150,
            },
            "Miscellaneous": {
                "Start Games in Fullscreen Mode": True,
            },
            "Input/Output": {
                "Keyboard": "Null",
                "Pad": "SDL",
            },
        }

    def build_extra_config_patch(
        self, profile: str, roms_dir: Path, bios_dir: Path, saves_dir: Path, storage_dir: Optional[Path] = None
    ) -> dict[str, Any]:
        if storage_dir is None:
            return {}
        return {
            "/dev_hdd0/": str(storage_dir / "dev_hdd0").rstrip("/") + "/",
        }
