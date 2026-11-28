"""Xenia Canary Linux (Xbox 360) emulator plugin."""
from pathlib import Path
from typing import Any, Optional

from .base import EmulatorPlugin


class XeniaPlugin(EmulatorPlugin):
    def __init__(self):
        super().__init__(
            id="xenia",
            name="Xenia Canary (Xbox 360)",
            systems=["xbox360"],
            rom_extensions=[".iso", ".xex", ".zar"],
            appimage_filename="XeniaCanary.AppImage",
            github_repo="xenia-canary/xenia-canary-releases",
            asset_patterns=["linux", "AppImage"],
            supports_custom_appimage=True,
            launch_args_template='--fullscreen=true "{rom}"',
            config_format="toml",
            config_relpath=".local/share/Xenia/xenia-canary.config.toml",
            saves_subpath="content",
            native_saves_relpaths=[".local/share/Xenia/content"],
            native_saves_map=[(".local/share/Xenia/content", "content")],
            heavy_storage_name="content",
            heavy_storage_native_relpath=".local/share/Xenia/content",
            bios_requirements=[],
        )

    def build_profile_patch(
        self, profile: str, roms_dir: Path, bios_dir: Path, saves_dir: Path, storage_dir: Optional[Path] = None
    ) -> dict[str, Any]:
        is_deck = profile == "steam_deck"
        content_dir = str((storage_dir / "content") if storage_dir else (saves_dir / "content"))
        return {
            "GPU": {
                "gpu": "vulkan",
                "draw_resolution_scale_x": 1 if is_deck else 2,
                "draw_resolution_scale_y": 1 if is_deck else 2,
            },
            "Display": {
                "fullscreen": True,
            },
            "Storage": {
                "content_root": content_dir,
            },
        }
