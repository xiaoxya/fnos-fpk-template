#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

test_arch() (
    export TARGET_ARCH="$1"

    source scripts/architecture.sh

    test "$TARGET_ARCH" = "$2"
    test "$PACKAGE_ARCH" = "$3"
    test "$GNU_TRIPLET" = "$4"

    echo "[OK] Architecture: $1 -> $2 / $3"
)

test_arch amd64 amd64 x86 x86_64-linux-gnu
test_arch x86_64 amd64 x86 x86_64-linux-gnu
test_arch x86 amd64 x86 x86_64-linux-gnu

test_arch arm64 arm64 arm aarch64-linux-gnu
test_arch aarch64 arm64 arm aarch64-linux-gnu
test_arch arm arm64 arm aarch64-linux-gnu

if TARGET_ARCH=invalid bash -c '
    source scripts/architecture.sh
' >/dev/null 2>&1; then
    echo "[FAIL] Invalid architecture accepted"
    exit 1
else
    echo "[OK] Invalid architecture rejected"
fi

echo
echo "[OK] All architecture tests passed"
