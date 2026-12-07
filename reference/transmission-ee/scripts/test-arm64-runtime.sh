#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

export TARGET_ARCH=arm64

source "$ROOT/scripts/architecture.sh"

test "$EUID" -eq 0

python3 "$ROOT/scripts/validate-elf.py" \
    arm64 "$RUNTIME_DIR/bin"

python3 "$ROOT/scripts/validate-elf.py" \
    arm64 "$RUNTIME_DIR/lib"

mkdir -p "$CHROOT_DIR/workspace"

if mountpoint -q "$CHROOT_DIR/workspace"; then
    echo "[FAIL] workspace已被挂载"
    exit 1
fi

mount --bind "$ROOT" "$CHROOT_DIR/workspace"

trap 'umount "$CHROOT_DIR/workspace"' EXIT

chroot "$CHROOT_DIR" /bin/bash -s <<'CHROOT_SCRIPT'
set -euo pipefail

export LC_ALL=C

BIN="/workspace/runtime/arm64/bin"

echo "===== Architecture ====="

uname -m

dpkg --print-architecture

echo "===== Shared Libraries ====="

for F in "$BIN"/transmission-*; do

    echo
    echo "Checking: $(basename "$F")"

    RESULT="$(ldd "$F")"

    echo "$RESULT"

    if grep -q 'not found' <<< "$RESULT"; then
        echo "[FAIL] 存在缺失动态库"
        exit 1
    fi

done

echo
echo "===== Executable Test ====="

for F in "$BIN"/transmission-*; do
    "$F" --version
done

echo
echo "[OK] ARM64运行环境测试通过"
CHROOT_SCRIPT
