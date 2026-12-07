#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

source "$ROOT/versions.env"

export TARGET_ARCH=arm64

source "$ROOT/scripts/architecture.sh"

test "$EUID" -eq 0

test "$(chroot "$CHROOT_DIR" dpkg --print-architecture)" = arm64

export JOBS="${JOBS:-4}"

ARCHIVE="$ROOT/sources/transmission-${TRANSMISSION_VERSION}.tar.xz"

test -s "$ARCHIVE"

printf '%s  %s\n' \
    "$TRANSMISSION_SHA256" "$ARCHIVE" |
    sha256sum -c -

mkdir -p "$BUILD_DIR" "$STAGING_DIR"

mkdir -p "$CHROOT_DIR/workspace"

if mountpoint -q "$CHROOT_DIR/workspace"; then
    echo "[FAIL] workspace已挂载，请检查是否有其他构建任务"
    exit 1
fi

mount --bind "$ROOT" "$CHROOT_DIR/workspace"

trap 'umount "$CHROOT_DIR/workspace"' EXIT

chroot "$CHROOT_DIR" /usr/bin/env \
    TRANSMISSION_VERSION="$TRANSMISSION_VERSION" \
    SOURCE_DATE_EPOCH="$SOURCE_DATE_EPOCH" \
    JOBS="$JOBS" \
    /bin/bash -s <<'CHROOT_SCRIPT'
set -euo pipefail

export LC_ALL=C
export TZ=UTC

cd /workspace

VERSION="$TRANSMISSION_VERSION"

SRC="/workspace/build/arm64/source/transmission-$VERSION"
BUILD="/workspace/build/arm64/transmission-$VERSION"
STAGING="/workspace/staging/arm64/$VERSION"

mkdir -p \
    /workspace/build/arm64/source \
    "$BUILD" \
    "$STAGING"

if [ ! -d "$SRC" ]; then
    tar -xf \
        "/workspace/sources/transmission-$VERSION.tar.xz" \
        -C /workspace/build/arm64/source
fi

test -f "$SRC/CMakeLists.txt"

# RC6 ARM64 MULTIARCH FIX

MULTIARCH="$(gcc -print-multiarch)"

test "$MULTIARCH" = "aarch64-linux-gnu"

export PKG_CONFIG_PATH="/usr/lib/$MULTIARCH/pkgconfig:/usr/share/pkgconfig"

export CMAKE_LIBRARY_PATH="/usr/lib/$MULTIARCH:/lib/$MULTIARCH"

export CMAKE_INCLUDE_PATH="/usr/include/$MULTIARCH:/usr/include"

CURL_LIB="/usr/lib/$MULTIARCH/libcurl.so"
CURL_INCLUDE="/usr/include/$MULTIARCH"

test -f "$CURL_LIB"
test -f "$CURL_INCLUDE/curl/curl.h"

echo "===== ARM64 Multiarch Configuration ====="
echo "Multiarch: $MULTIARCH"
echo "CURL Library: $CURL_LIB"
echo "CURL Include: $CURL_INCLUDE"

cmake \
    -S "$SRC" \
    -B "$BUILD" \
    -G Ninja \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_LIBRARY_ARCHITECTURE="$MULTIARCH" \
    -DCMAKE_LIBRARY_PATH="$CMAKE_LIBRARY_PATH" \
    -DCMAKE_INCLUDE_PATH="$CMAKE_INCLUDE_PATH" \
    -DCURL_LIBRARY="$CURL_LIB" \
    -DCURL_INCLUDE_DIR="$CURL_INCLUDE" \
    -DCMAKE_INSTALL_PREFIX=/usr \
    -DENABLE_DAEMON=ON \
    -DENABLE_CLI=OFF \
    -DENABLE_UTILS=ON \
    -DENABLE_GTK=OFF \
    -DENABLE_QT=OFF \
    -DENABLE_MAC=OFF \
    -DENABLE_TESTS=OFF \
    -DENABLE_NLS=OFF \
    -DENABLE_UTP=ON \
    -DREBUILD_WEB=OFF \
    -DINSTALL_WEB=OFF \
    -DINSTALL_DOC=OFF \
    -DWITH_CRYPTO=openssl \
    -DWITH_SYSTEMD=OFF \
    -DWITH_INOTIFY=ON

cmake --build "$BUILD" --parallel "$JOBS"

DESTDIR="$STAGING" cmake --install "$BUILD"

mkdir -p /workspace/runtime/arm64/bin

cp -a "$STAGING/usr/bin"/transmission-* \
    /workspace/runtime/arm64/bin/

echo "===== ARM64 Transmission Version ====="

/workspace/runtime/arm64/bin/transmission-daemon --version

echo "[OK] ARM64核心编译完成"
CHROOT_SCRIPT

echo "===== ELF Architecture ====="

file "$RUNTIME_DIR/bin"/transmission-*

echo
echo "[OK] ARM64 Core Build Completed"
