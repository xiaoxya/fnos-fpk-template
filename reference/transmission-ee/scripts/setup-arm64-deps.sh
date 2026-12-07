#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

export TARGET_ARCH=arm64

source "$ROOT/scripts/architecture.sh"

test "$EUID" -eq 0

test -x "$CHROOT_DIR/bin/bash"

test "$(chroot "$CHROOT_DIR" dpkg --print-architecture)" = arm64

echo "===== ARM64 Build Dependencies ====="

chroot "$CHROOT_DIR" apt-get update

chroot "$CHROOT_DIR" apt-get install -y \
    build-essential \
    gcc \
    g++ \
    cmake \
    ninja-build \
    pkg-config \
    autoconf \
    automake \
    libtool \
    git \
    curl \
    ca-certificates \
    python3 \
    libcurl4-openssl-dev \
    libssl-dev \
    libevent-dev \
    libminiupnpc-dev \
    libnatpmp-dev \
    libpsl-dev \
    libdeflate-dev \
    zlib1g-dev \
    patchelf \
    binutils \
    file

mkdir -p "$LOCK_DIR"

chroot "$CHROOT_DIR" dpkg-query \
    -W -f='${Package}\t${Version}\t${Architecture}\n' |
    LC_ALL=C sort > "$LOCK_DIR/bookworm-packages.current"

echo
echo "===== Toolchain ====="

chroot "$CHROOT_DIR" gcc -dumpmachine

chroot "$CHROOT_DIR" cmake --version

chroot "$CHROOT_DIR" ninja --version

echo "[OK] ARM64编译环境准备完成"
