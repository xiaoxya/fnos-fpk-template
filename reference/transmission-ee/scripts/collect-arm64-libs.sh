#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

export TARGET_ARCH=arm64

source "$ROOT/scripts/architecture.sh"

test "$EUID" -eq 0

test "$(chroot "$CHROOT_DIR" dpkg --print-architecture)" = arm64

test -x "$RUNTIME_DIR/bin/transmission-daemon"

mkdir -p "$CHROOT_DIR/workspace"

mkdir -p "$RUNTIME_DIR/lib"

mkdir -p "$RUNTIME_DIR/licenses/transmission"

if mountpoint -q "$CHROOT_DIR/workspace"; then
    echo "[FAIL] workspace已经挂载"
    exit 1
fi

mount --bind "$ROOT" "$CHROOT_DIR/workspace"

trap 'umount "$CHROOT_DIR/workspace"' EXIT

echo "===== ARM64 Library Collection ====="

chroot "$CHROOT_DIR" /usr/bin/env \
    RUNTIME_BASE=/workspace/runtime/arm64 \
    /bin/bash /workspace/scripts/collect-libs.sh

echo
echo "===== Runtime Size ====="

du -sh "$RUNTIME_DIR/bin"
du -sh "$RUNTIME_DIR/lib"

echo
echo "===== Library Count ====="

find "$RUNTIME_DIR/lib" -maxdepth 1 \
    -type f | wc -l

echo "[OK] ARM64动态库收集完成"
