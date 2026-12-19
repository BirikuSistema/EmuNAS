#!/usr/bin/env bash
#
# EmuNAS Installer for SteamOS / Linux
# License: MIT
#
set -e

APP_NAME="EmuNAS (NAS ROMs para EmuDeck)"
TARGET_DIR="$HOME/.local/share/nas-roms"
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
APPS_DIR="$HOME/.local/share/applications"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "===================================================="
echo "    Installing $APP_NAME"
echo "===================================================="

if [ "$EUID" -eq 0 ]; then
    echo "Please run this installer as your normal user (e.g. deck), not with sudo."
    exit 1
fi

mkdir -p "$TARGET_DIR" "$APPS_DIR" "$DESKTOP_DIR"

# 1. Copy application files
echo "-> Copying application files to $TARGET_DIR..."
cp -f "$SCRIPT_DIR/app/emunas_app.py" "$TARGET_DIR/emunas_app.py"
cp -f "$SCRIPT_DIR/app/emunas_app.py" "$TARGET_DIR/nas_roms_app.py"
rm -rf "$TARGET_DIR/emunas"
cp -r "$SCRIPT_DIR/app/emunas" "$TARGET_DIR/emunas"
if [ -f "$SCRIPT_DIR/app/emunas.pyz" ]; then
    cp -f "$SCRIPT_DIR/app/emunas.pyz" "$TARGET_DIR/emunas.pyz"
fi
cp -f "$SCRIPT_DIR/app/emunas.svg" "$TARGET_DIR/emunas.svg"
cp -f "$SCRIPT_DIR/app/emunas.svg" "$TARGET_DIR/nas-roms.svg"
chmod +x "$TARGET_DIR/emunas_app.py" "$TARGET_DIR/nas_roms_app.py"

# 2. Check / Setup Python environment with PySide6 or PyQt6
echo "-> Checking Python Qt bindings..."
if python3 -c "import PySide6" >/dev/null 2>&1 || python3 -c "import PyQt6" >/dev/null 2>&1; then
    PYTHON_EXEC="python3"
    echo "   Qt bindings already available in system Python."
elif [ -f "$TARGET_DIR/venv/bin/python" ] && "$TARGET_DIR/venv/bin/python" -c "import PySide6" >/dev/null 2>&1; then
    PYTHON_EXEC="$TARGET_DIR/venv/bin/python"
    echo "   Existing virtual environment with PySide6 found."
else
    echo "   Creating isolated Python virtual environment in $TARGET_DIR/venv..."
    VENV_DIR="$TARGET_DIR/venv"
    if [ ! -d "$VENV_DIR" ]; then
        python3 -m venv "$VENV_DIR" 2>/dev/null || python3 -m venv --without-pip "$VENV_DIR"
    fi

    PYTHON_EXEC="$VENV_DIR/bin/python"

    if ! "$VENV_DIR/bin/pip" --version >/dev/null 2>&1; then
        echo "   Bootstrapping pip..."
        curl -sS https://bootstrap.pypa.io/get-pip.py -o "$TARGET_DIR/get-pip.py"
        "$PYTHON_EXEC" "$TARGET_DIR/get-pip.py" --no-warn-script-location
        rm -f "$TARGET_DIR/get-pip.py"
    fi

    echo "   Installing PySide6 (this takes about a minute)..."
    "$VENV_DIR/bin/pip" install --quiet --upgrade pip
    "$VENV_DIR/bin/pip" install --quiet PySide6
    echo "   PySide6 installed successfully."
fi

# 3. Create launcher script
echo "-> Creating launcher..."
LAUNCHER="$TARGET_DIR/lanzador.sh"
cat <<EOF > "$LAUNCHER"
#!/usr/bin/env bash
cd "$TARGET_DIR"
exec "$PYTHON_EXEC" "$TARGET_DIR/emunas_app.py" "\$@"
EOF
chmod +x "$LAUNCHER"

# 4. Create desktop shortcuts
DESKTOP_ENTRY="[Desktop Entry]
Type=Application
Name=EmuNAS
GenericName=NAS ROMs Mounter for EmuDeck
Comment=Mount NAS shares (NFS/SMB) and link ROMs in EmuDeck
Exec=$LAUNCHER
Icon=$TARGET_DIR/emunas.svg
Terminal=false
Categories=Utility;Game;
StartupNotify=true
"

echo "-> Creating Desktop and Application Menu shortcuts..."
echo "$DESKTOP_ENTRY" > "$APPS_DIR/emunas.desktop"
echo "$DESKTOP_ENTRY" > "$APPS_DIR/nas-roms.desktop"
echo "$DESKTOP_ENTRY" > "$DESKTOP_DIR/EmuNAS.desktop"
rm -f "$DESKTOP_DIR/nas-roms.desktop" 2>/dev/null || true
chmod +x "$DESKTOP_DIR/EmuNAS.desktop" 2>/dev/null || true

if command -v gio >/dev/null 2>&1; then
    gio set "$DESKTOP_DIR/EmuNAS.desktop" metadata::trusted true 2>/dev/null || true
fi

echo ""
echo "===================================================="
echo "    Installation Complete!"
echo "===================================================="
echo "Launching EmuNAS..."
echo ""

pkill -f "nas_roms_app.py" 2>/dev/null || true
pkill -f "emunas_app.py" 2>/dev/null || true
nohup "$LAUNCHER" >/dev/null 2>&1 &
