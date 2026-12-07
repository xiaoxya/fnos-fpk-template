#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

APP="${FPK_PACKAGE_DIR:-$ROOT/package/transmission-ee}"
OUTPUT="${FPK_OUTPUT_DIR:-$ROOT/output}"

mkdir -p "$OUTPUT" "$ROOT/logs"

cd "$APP"

echo "=========================================="
echo " Transmission EE for fnOS"
echo "=========================================="

VERSION="$(awk -F= '
    /^version[[:space:]]*=/ {
        gsub(/[[:space:]]/, "", $2)
        print $2
    }' manifest)"

ARCH="$(awk -F= '
    /^platform[[:space:]]*=/ {
        gsub(/[[:space:]]/, "", $2)
        print $2
    }' manifest)"

case "$ARCH" in
    x86|arm) ;;
    *)
        echo "[FAIL] 无效的FPK架构: $ARCH"
        exit 1
        ;;
esac

echo "Version: $VERSION"
echo "Architecture: $ARCH"

# RC7: compile the gateway from the current source snapshot.
case "$ARCH" in
    x86) GATEWAY_ARCH=amd64 ;;
    arm) GATEWAY_ARCH=arm64 ;;
esac

"$ROOT/scripts/build-gateway.sh"     "$GATEWAY_ARCH" "$APP"

python3 "$ROOT/scripts/validate-elf.py"     "$GATEWAY_ARCH" "$APP/app"

[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9]+)?$ ]] || {
    echo "[FAIL] 版本格式错误"
    exit 1
}

FNPACK_BIN="${FNPACK_BIN:-fnpack}"
command -v "$FNPACK_BIN" >/dev/null
command -v python3 >/dev/null

echo
echo "===== 检查运行文件 ====="

for F in \
    app/bin/transmission-daemon \
    app/bin/transmission-remote \
    app/bin/manage-config.py \
    app/bin/log-writer.py \
    app/web/index.html \
    ICON.PNG \
    ICON_256.PNG
do
    test -s "$F"
    echo "[OK] $F"
done

echo
echo "===== 检查JSON ====="

for F in \
    config/privilege \
    config/resource \
    wizard/install \
    wizard/config \
    app/ui/config
do
    python3 -m json.tool "$F" >/dev/null
    echo "[OK] $F"
done

echo
echo "===== 检查Shell脚本 ====="

for F in cmd/*; do
    bash -n "$F"
    chmod 755 "$F"
    echo "[OK] $F"
done

echo
echo "===== 检查Python脚本 ====="

python3 - <<'PY'
import ast
from pathlib import Path

for f in Path("app/bin").glob("*.py"):
    ast.parse(f.read_text())
    print("[OK]", f)
PY

echo
echo "===== 清理构建残留 ====="

find app -name '.DS_Store' -delete

find app -type d -name '__pycache__' \
    -prune -exec rm -rf {} +

rm -f transmission-ee.fpk

echo
echo "===== 构建FPK ====="

"$FNPACK_BIN" build --nosign \
    2>&1 | tee "$ROOT/logs/fpk-${VERSION}-${ARCH}.log"

test -s transmission-ee.fpk

NAME="transmission-ee_${VERSION}_${ARCH}.fpk"

install -m 644 transmission-ee.fpk "$OUTPUT/$NAME"

cd "$OUTPUT"

sha256sum "$NAME" > "${NAME}.sha256"

echo
echo "=========================================="
echo " 构建成功"
echo "=========================================="

ls -lh "$NAME"

cat "${NAME}.sha256"

echo "Output: $OUTPUT/$NAME"
