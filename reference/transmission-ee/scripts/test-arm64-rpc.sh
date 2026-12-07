#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

source "$ROOT/versions.env"

export TARGET_ARCH=arm64

source "$ROOT/scripts/architecture.sh"

test "$EUID" -eq 0

test -x "$PACKAGE_DIR/app/bin/transmission-daemon"

test -s "$PACKAGE_DIR/app/web/index.html"

mkdir -p "$CHROOT_DIR/workspace"

if mountpoint -q "$CHROOT_DIR/workspace"; then
    echo "[FAIL] workspace已经挂载"
    exit 1
fi

mount --bind "$ROOT" "$CHROOT_DIR/workspace"

trap 'umount "$CHROOT_DIR/workspace"' EXIT

chroot "$CHROOT_DIR" /usr/bin/env \
    TRANSMISSION_VERSION="$TRANSMISSION_VERSION" \
    FPK_APP_DIR=/workspace/package-work/arm64/transmission-ee/app \
    python3 /workspace/scripts/test-rpc.py

echo
echo "[OK] ARM64 RPC回归测试通过"
