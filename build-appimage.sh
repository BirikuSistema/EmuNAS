#!/usr/bin/env bash
#
# Builds the standalone Linux x86_64 EmuNAS-x86_64.AppImage binary
# Packages app/emunas/ + app/emunas_app.py into app/emunas.pyz and embeds it via Go.
#
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT_FILE="$SCRIPT_DIR/EmuNAS-x86_64.AppImage"

cd "$SCRIPT_DIR/app"

echo "-> Packaging emunas Python zipapp (emunas.pyz)..."
python3 - <<'EOF'
import os
import zipfile
from pathlib import Path

app_dir = Path(".")
pyz_path = app_dir / "emunas.pyz"
with zipfile.ZipFile(pyz_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
    zf.write(app_dir / "emunas_app.py", "__main__.py")
    for root, dirs, files in os.walk(app_dir / "emunas"):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for fn in files:
            if fn.endswith(".pyc"):
                continue
            full = Path(root) / fn
            zf.write(full, full.as_posix())
EOF

if [ ! -f go.mod ]; then
    go mod init emunas >/dev/null 2>&1 || true
fi

echo "-> Building static Linux x86_64 ELF binary..."
CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -ldflags="-s -w" -o "$OUT_FILE" main.go

# Stamp the official AppImage Type-2 magic bytes ("AI\x02") into ELF e_ident[8..10]
python3 - "$OUT_FILE" <<'EOF'
import sys
path = sys.argv[1]
with open(path, "r+b") as f:
    f.seek(8)
    f.write(b"AI\x02")
EOF

chmod +x "$OUT_FILE"
echo "-> Built successfully: $OUT_FILE ($(du -h "$OUT_FILE" | awk '{print $1}'))"
