#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

FPK="${1:?Usage: verify-fpk.sh FILE.fpk}"

FPK="$(realpath "$FPK")"

test -s "$FPK"

TEMP="$(mktemp -d)"

trap 'rm -rf "$TEMP"' EXIT

echo "===== FPK Manifest ====="

tar -xOf "$FPK" manifest > "$TEMP/manifest"

cat "$TEMP/manifest"

ARCH="$(awk -F= '
    /^platform[[:space:]]*=/ {
        gsub(/[[:space:]]/, "", $2)
        print $2
    }' "$TEMP/manifest")"

case "$ARCH" in
    x86)
        TARGET=amd64
        ;;
    arm)
        TARGET=arm64
        ;;
    *)
        echo "[FAIL] Unsupported platform: $ARCH"
        exit 1
        ;;
esac

echo
echo "===== SHA256 ====="

if [ -f "$FPK.sha256" ]; then
    (
        cd "$(dirname "$FPK")"
        sha256sum -c "$(basename "$FPK").sha256"
    )
else
    echo "[FAIL] 缺少SHA256校验文件"
    exit 1
fi

echo
echo "===== Extract Application ====="

tar -xOf "$FPK" app.tgz > "$TEMP/app.tgz"

mkdir -p "$TEMP/app"

tar --no-same-owner --no-same-permissions \
    -xzf "$TEMP/app.tgz" -C "$TEMP/app"

echo
echo "===== ELF Verification ====="

python3 "$ROOT/scripts/validate-elf.py" \
    "$TARGET" "$TEMP/app"

test -s "$TEMP/app/bin/transmission-daemon"
test -s "$TEMP/app/web/index.html"

echo
echo "===== Gateway Schema Verification ====="

"$ROOT/scripts/sync-gateway-schema.sh" \
    check "$TEMP/app"


echo
echo "===== Package Size ====="

du -sh "$FPK"

echo
echo "[OK] FPK verification passed"
echo "Platform: $ARCH"
echo "Architecture: $TARGET"
echo "Package: $FPK"
