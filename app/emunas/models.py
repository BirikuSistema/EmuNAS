"""Typed data models for EmuNAS v5.0."""
from dataclasses import asdict, dataclass, field
from typing import Any, Optional


@dataclass
class ShareConfig:
    id: str
    name: str
    protocol: str = "nfs"
    remote: str = ""
    subdir: str = ""
    sync_saves: bool = False
    sync_bios: bool = False
    sync_media: bool = False
    dolphin_bookmark: bool = True
    vers: Optional[str] = None
    saves_initialized: bool = False
    initial_saves_direction: Optional[str] = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ShareConfig":
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in known}
        return cls(**filtered)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if d.get("initial_saves_direction") is None:
            d.pop("initial_saves_direction", None)
        return d


@dataclass
class EmulatorState:
    id: str
    installed: bool = False
    install_mode: str = "appimage"  # "appimage" | "flatpak" | "custom"
    appimage_path: str = ""
    custom_url: str = ""
    installed_version: str = ""
    profile: str = "auto"  # "auto" | "steam_deck" | "steam_machine"
    storage_location: str = "local"  # "local" | "nas"
    custom_saves_path: str = ""
    custom_launch_args: str = ""

    @classmethod
    def from_dict(cls, emu_id: str, data: dict[str, Any]) -> "EmulatorState":
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in known and k != "id"}
        return cls(id=emu_id, **filtered)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CustomEmulatorSpec:
    id: str
    name: str
    system: str
    rom_extensions: list[str] = field(default_factory=list)
    appimage_path: str = ""
    custom_url: str = ""
    launch_args_template: str = '"{rom}"'
    saves_native_path: str = ""
    bios_subdir: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CustomEmulatorSpec":
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in known}
        return cls(**filtered)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class GameEntry:
    id: str
    title: str
    system: str
    emulator_id: str
    rom_path: str
    launch_cmd: str
    launch_args: list[str] = field(default_factory=list)
    included: bool = True
    collection: str = ""
    desktop_input: bool = False
    icon_path: str = ""
    grid_p: str = ""
    grid_h: str = ""
    hero: str = ""
    logo: str = ""
    steam_appid: int = 0


@dataclass
class BackupEntry:
    name: str
    path: str
    location: str
    mtime: float
    size: int
    date: str
    origin: str  # "local" | "nas"
    kind: str  # "auto" | "manual" | "restore"
    emulator: str = ""


@dataclass
class AppConfig:
    schema_version: int = 5
    nas_ip: str = ""
    steam_ip: str = ""
    smb_user: str = ""
    smb_password_saved: bool = False
    roms_path: str = ""
    lang: str = "es"
    hardware_profile: str = ""  # "" (auto) | "steam_deck" | "steam_machine"
    saves_sync_interval_min: int = 5
    max_saves_backups: int = 20
    shares: list[dict[str, Any]] = field(default_factory=list)
    links: list[dict[str, Any]] = field(default_factory=list)
    installed_units: list[str] = field(default_factory=list)
    emulators: dict[str, dict[str, Any]] = field(default_factory=dict)
    custom_emulators: list[dict[str, Any]] = field(default_factory=list)
    steam: dict[str, Any] = field(default_factory=lambda: {
        "api_key": "",
        "excluded_games": [],
        "managed_appids": [],
        "use_collections": True,
        "include_emulators": True,
        "console_collections": {},
        "game_collections": {},
        "custom_collections": [],
        "last_sync": "",
    })
    ignored_migration_path: str = ""
    last_saves_sync: str = ""
