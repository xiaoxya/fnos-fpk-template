#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

source "$ROOT/versions.env"

export TARGET_ARCH=arm64

source "$ROOT/scripts/architecture.sh"

FNPACK="$ROOT/tools/fnpack"

echo "===== Verify fnpack ====="

test -x "$FNPACK"

(
    cd "$ROOT/tools"
    sha256sum -c ../locks/fnpack.sha256
)

echo "===== Prepare Package ====="

"$ROOT/scripts/prepare-arm64-package.sh"

echo "===== RPC Regression Test ====="

"$ROOT/scripts/test-arm64-rpc.sh"

echo "===== Package ARM64 FPK ====="

mkdir -p "$OUTPUT_DIR"

FPK_PACKAGE_DIR="$PACKAGE_DIR" \
FPK_OUTPUT_DIR="$OUTPUT_DIR" \
FNPACK_BIN="$FNPACK" \
    "$ROOT/scripts/package-original.sh"

NAME="transmission-ee_${PACKAGE_VERSION}_arm.fpk"

(
    cd "$OUTPUT_DIR"

    sha256sum -c "${NAME}.sha256"
)

echo
echo "===== ARM64 FPK Result ====="

ls -lh "$OUTPUT_DIR/$NAME"

echo
echo "[OK] ARM64 FPK打包完成"
echo "Output: $OUTPUT_DIR/$NAME"
