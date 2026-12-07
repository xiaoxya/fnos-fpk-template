#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

source "$ROOT/versions.env"

export TARGET_ARCH=arm64

source "$ROOT/scripts/architecture.sh"

SOURCE="$ROOT/package/transmission-ee"

echo "===== Prepare ARM64 FPK ====="

test -s "$SOURCE/manifest"
test -s "$SOURCE/app/web/index.html"
test -x "$RUNTIME_DIR/bin/transmission-daemon"
test -d "$RUNTIME_DIR/lib"

python3 "$ROOT/scripts/validate-elf.py" \
    arm64 "$RUNTIME_DIR"

mkdir -p "$PACKAGE_DIR"

rsync -a --delete \
    --exclude='/app/bin/transmission-*' \
    --exclude='/app/bin/fnos-fpk-gateway' \
    --exclude='/app/lib/' \
    --exclude='/app/licenses/libraries/' \
    --exclude='/app/licenses/transmission/' \
    --exclude='*.fpk' \
    --exclude='__pycache__/' \
    "$SOURCE/" "$PACKAGE_DIR/"

mkdir -p \
    "$PACKAGE_DIR/app/bin" \
    "$PACKAGE_DIR/app/lib" \
    "$PACKAGE_DIR/app/licenses/libraries" \
    "$PACKAGE_DIR/app/licenses/transmission"

find "$PACKAGE_DIR/app/bin" \
    -maxdepth 1 \
    -name 'transmission-*' \
    -type f -delete

cp -a "$RUNTIME_DIR/bin"/transmission-* \
    "$PACKAGE_DIR/app/bin/"

rsync -a --delete \
    "$RUNTIME_DIR/lib/" \
    "$PACKAGE_DIR/app/lib/"

rsync -a --delete \
    "$RUNTIME_DIR/licenses/libraries/" \
    "$PACKAGE_DIR/app/licenses/libraries/"

tar -xOf \
    "$ROOT/sources/transmission-${TRANSMISSION_VERSION}.tar.xz" \
    "transmission-${TRANSMISSION_VERSION}/COPYING" \
    > "$PACKAGE_DIR/app/licenses/transmission/COPYING"

python3 - "$PACKAGE_DIR/manifest" "$PACKAGE_VERSION" <<'PY'
import sys
import re
from pathlib import Path

p = Path(sys.argv[1])
version = sys.argv[2]
s = p.read_text()

s, n = re.subn(
    r"(?m)^platform\s*=.*$",
    "platform=arm",
    s
)

assert n == 1, "manifest platform异常"

s, n = re.subn(
    r"(?m)^version\s*=.*$",
    "version=" + version,
    s
)

assert n == 1, "manifest version异常"

p.write_text(s)
print("[OK] ARM manifest")
PY

# RC7: install the correct ARM64 gateway before ELF validation.
"$ROOT/scripts/build-gateway.sh" arm64 "$PACKAGE_DIR"

echo "===== Package ELF Validation ====="

python3 "$ROOT/scripts/validate-elf.py" \
    arm64 "$PACKAGE_DIR/app"

echo "===== Package Static Check ====="

FPK_PACKAGE_DIR="$PACKAGE_DIR" \
    "$ROOT/scripts/check.sh"

echo
echo "[OK] ARM64 FPK工程准备完成"
echo "Package: $PACKAGE_DIR"
