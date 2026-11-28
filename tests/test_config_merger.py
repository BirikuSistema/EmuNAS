"""Tests for non-destructive config_merger across INI, QtINI, TOML, YAML, and XML."""
from pathlib import Path

from emunas.emulators import get_emulator
from emunas.services.config_merger import (
    apply_emulator_profile,
    merge_ini_text,
    merge_toml_text,
    merge_xml_text,
    merge_yaml_text,
)


def test_merge_qt_ini_preserves_custom_keys():
    existing = (
        "[General]\n"
        "confirm_before_closing=false\n"
        "\n"
        "[Renderer]\n"
        "backend=0\n"
        "custom_user_shader=crt-royale\n"
    )
    out = merge_ini_text(existing, {"Renderer": {"backend": "1", "fullscreen_mode": "1"}})
    assert "confirm_before_closing=false" in out
    assert "custom_user_shader=crt-royale" in out
    assert "backend=1" in out
    assert "fullscreen_mode=1" in out


def test_merge_toml_preserves_user_keys():
    existing = (
        "# User comment\n"
        "[General]\n"
        "Fullscreen = false\n"
        "userCustomFlag = 42\n"
    )
    out = merge_toml_text(existing, {"General": {"Fullscreen": True}, "GPU": {"screenWidth": 1280}})
    assert "# User comment" in out
    assert "userCustomFlag = 42" in out
    assert "Fullscreen = true" in out
    assert "[GPU]" in out
    assert "screenWidth = 1280" in out


def test_merge_yaml_preserves_user_keys():
    existing = (
        "Core:\n"
        "  PPU Decoder: Recompiler (LLVM)\n"
        "Video:\n"
        "  Renderer: OpenGL\n"
        "  Anisotropic Filter: 16\n"
    )
    out = merge_yaml_text(existing, {"Video": {"Renderer": "Vulkan", "Resolution": "1280x720"}})
    assert "PPU Decoder: Recompiler (LLVM)" in out
    assert "Anisotropic Filter: 16" in out
    assert "Renderer: Vulkan" in out
    assert "Resolution: 1280x720" in out


def test_merge_xml_preserves_user_nodes():
    existing = '<?xml version="1.0" encoding="UTF-8"?><content><custom_key>keep_me</custom_key><Graphic><api>0</api></Graphic></content>'
    out = merge_xml_text(existing, {"fullscreen": "true", "Graphic": {"api": "1"}})
    assert "<custom_key>keep_me</custom_key>" in out
    assert "<fullscreen>true</fullscreen>" in out
    assert "<api>1</api>" in out


def test_apply_profile_deck_vs_machine(tmp_path: Path):
    home = tmp_path / "home"
    emu_base = tmp_path / "Emulation"
    cfg = {
        "roms_path": str(emu_base / "roms"),
        "shares": [],
        "emulators": {},
    }

    for eid in ("eden", "lichii", "pcsx2", "rpcs3", "shadps4", "cemu", "xemu"):
        plugin = get_emulator(eid)
        assert plugin is not None
        p_deck = apply_emulator_profile(plugin, cfg, profile_override="steam_deck", home_override=home)
        assert p_deck.is_file()
        deck_txt = p_deck.read_text(encoding="utf-8")

        p_mach = apply_emulator_profile(plugin, cfg, profile_override="steam_machine", home_override=home)
        mach_txt = p_mach.read_text(encoding="utf-8")
        assert deck_txt != mach_txt or eid in ("eden", "lichii")
