#!/usr/bin/env bash
#
# EmuNAS Uninstaller
# Restores original EmuDeck folders, removes systemd units, and deletes desktop shortcuts.
#
set -e

TARGET_DIR="$HOME/.local/share/nas-roms"
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
APPS_DIR="$HOME/.local/share/applications"

if [ -f "$TARGET_DIR/lanzador.sh" ]; then
    echo "-> Restoring original folders and removing systemd units..."
    "$TARGET_DIR/lanzador.sh" --uninstall || true
fi

echo "-> Removing application files and shortcuts..."
rm -f "$APPS_DIR/emunas.desktop" "$APPS_DIR/nas-roms.desktop"
rm -f "$DESKTOP_DIR/EmuNAS.desktop" "$DESKTOP_DIR/nas-roms.desktop"
rm -rf "$TARGET_DIR"

echo "EmuNAS has been completely uninstalled."
