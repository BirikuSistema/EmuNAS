"""Base classes for RunnerPlugin (extensible to Faugus) and EmulatorPlugin."""
from dataclasses import dataclass, field
from pathlib import Path
import shlex
from typing import Any, Optional


@dataclass
class BiosRequirement:
    label: str
    subdir: str  # Relative to ~/Emulation/bios/
    patterns: list[str]  # Glob patterns or exact filenames
    required: bool = True
    target_subdir: str = ""  # Where the emulator expects it (if different)


@dataclass
class RunnerPlugin:
    """Extensible runner interface (supports Emulators and future PC runners like Faugus)."""

    id: str
    name: str
    kind: str = "emulator"  # "emulator" | "runner"
    appimage_filename: str = ""
    github_repo: str = ""
    asset_patterns: list[str] = field(default_factory=lambda: ["x86_64", "AppImage"])
    flatpak_id: str = ""
    supports_custom_appimage: bool = True
    is_custom: bool = False
    launch_args_template: str = '"{rom}"'

    def launch_command(self, exe_path: Path, rom_path: Path, template_override: Optional[str] = None) -> list[str]:
        tmpl = (template_override or self.launch_args_template or '"{rom}"').strip()
        if not tmpl:
            return [str(exe_path), str(rom_path)]
        try:
            rendered = tmpl.replace("{rom}", str(rom_path))
            args = shlex.split(rendered)
        except ValueError:
            args = [str(rom_path)]
        if not args:
            args = [str(rom_path)]
        return [str(exe_path), *args]


@dataclass
class EmulatorPlugin(RunnerPlugin):
    """Declarative specification for a supported Linux emulator."""

    systems: list[str] = field(default_factory=list)
    rom_extensions: list[str] = field(default_factory=list)
    config_format: str = "ini"  # "ini" | "qt_ini" | "toml" | "yml" | "xml" | "none"
    config_relpath: str = ""  # Relative to HOME
    alt_config_relpath: str = ""  # Optional duplicate config location (e.g. DuckStation / shadPS4)
    extra_config_relpath: str = ""  # e.g. RPCS3 vfs.yml
    saves_subpath: str = ""  # Subpath inside ~/Emulation/saves/<id>/
    native_saves_relpaths: list[str] = field(default_factory=list)  # Legacy list fallback
    native_saves_map: list[tuple[str, str]] = field(default_factory=list)  # [(native_relpath, unified_subpath)]
    heavy_storage_name: str = ""  # e.g. "nand", "dev_hdd0", "games", "mlc01", "xbox_hdd.qcow2", "content"
    heavy_storage_native_relpath: str = ""  # Relative to HOME
    heavy_storage_is_file: bool = False
    storage_saves_relpath: str = ""  # Subpath inside heavy storage to symlink -> ~/Emulation/saves/<id>/
    bios_requirements: list[BiosRequirement] = field(default_factory=list)
    bios_target_relpath: str = ""  # Relative to HOME

    def effective_saves_map(self) -> list[tuple[str, str]]:
        """Returns [(native_path_or_relpath, unified_subpath)] pairs."""
        if self.native_saves_map:
            return list(self.native_saves_map)
        return [(rel, self.saves_subpath) for rel in self.native_saves_relpaths]

    def build_profile_patch(
        self,
        profile: str,
        roms_dir: Path,
        bios_dir: Path,
        saves_dir: Path,
        storage_dir: Optional[Path] = None,
    ) -> dict[str, Any]:
        """Returns a nested dict patch for config_merger."""
        return {}

    def build_extra_config_patch(
        self,
        profile: str,
        roms_dir: Path,
        bios_dir: Path,
        saves_dir: Path,
        storage_dir: Optional[Path] = None,
    ) -> dict[str, Any]:
        """Optional patch for extra_config_relpath (e.g. RPCS3 vfs.yml)."""
        return {}
