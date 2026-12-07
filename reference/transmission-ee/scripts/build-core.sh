#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

source "$ROOT/versions.env"

CHROOT="$ROOT/chroot/bookworm"
APP="$ROOT/package/transmission-ee/app"

test "$EUID" -eq 0
test -x "$CHROOT/bin/bash"

mkdir -p "$CHROOT/workspace"

OWN_MOUNT=0

if ! mountpoint -q "$CHROOT/workspace"; then
    mount --bind "$ROOT" "$CHROOT/workspace"
    OWN_MOUNT=1
fi

cleanup() {
    if [ "$OWN_MOUNT" = "1" ]; then
        umount "$CHROOT/workspace"
    fi
}

trap cleanup EXIT

SOURCE="$ROOT/sources/transmission-$TRANSMISSION_VERSION"

if [ ! -d "$SOURCE" ]; then

    tar -xJf \
        "$ROOT/sources/transmission-$TRANSMISSION_VERSION.tar.xz" \
        -C "$ROOT/sources"

fi

chroot "$CHROOT" /bin/bash -s -- \
    "$TRANSMISSION_VERSION" \
    "${JOBS:-$(nproc)}" \
    "$SOURCE_DATE_EPOCH" <<'CHROOT_SCRIPT'

set -euo pipefail

VERSION="$1"
JOBS="$2"

export SOURCE_DATE_EPOCH="$3"
export TZ=UTC
export LC_ALL=C

cd /workspace

SOURCE="sources/transmission-$VERSION"
BUILD="build/transmission-bookworm"
STAGING="/workspace/staging-bookworm"

mkdir -p "$BUILD"

cmake \
    -S "$SOURCE" \
    -B "$BUILD" \
    -G Ninja \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX=/usr \
    -DENABLE_DAEMON=ON \
    -DENABLE_UTILS=ON \
    -DENABLE_CLI=OFF \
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

cmake --build "$BUILD" \
    --parallel "$JOBS"

mkdir -p "$STAGING"

DESTDIR="$STAGING" cmake --install "$BUILD"

mkdir -p \
    runtime/bin \
    runtime/lib \
    runtime/licenses/transmission

find runtime/bin \
    -maxdepth 1 \
    -name 'transmission-*' \
    -type f -delete

cp -a "$STAGING/usr/bin"/transmission-* \
    runtime/bin/

find "$SOURCE" \
    -maxdepth 1 \
    -type f \
    \( -iname 'COPYING*' \
       -o -iname 'LICENSE*' \
       -o -iname 'AUTHORS*' \) \
    -exec cp {} runtime/licenses/transmission/ \;

bash scripts/collect-libs.sh

./runtime/bin/transmission-daemon --version

CHROOT_SCRIPT

mkdir -p "$APP"/{bin,lib,licenses}

cp -a "$ROOT/runtime/bin"/transmission-* \
    "$APP/bin/"

rsync -a --delete \
    "$ROOT/runtime/lib/" "$APP/lib/"

mkdir -p "$APP/licenses/libraries"
mkdir -p "$APP/licenses/transmission"

rsync -a --delete \
    "$ROOT/runtime/licenses/libraries/" \
    "$APP/licenses/libraries/"

rsync -a --delete \
    "$ROOT/runtime/licenses/transmission/" \
    "$APP/licenses/transmission/"

echo "[OK] Transmission核心构建并集成完成"
