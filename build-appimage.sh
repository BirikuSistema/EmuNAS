#!/usr/bin/env bash
#
# Builds the standalone Linux x86_64 EmuNAS-x86_64.AppImage binary
# Works on macOS or Linux using Go cross-compilation.
#
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT_FILE="$SCRIPT_DIR/EmuNAS-x86_64.AppImage"

cd "$SCRIPT_DIR/app"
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
