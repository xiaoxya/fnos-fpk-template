#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

source "$ROOT/scripts/architecture.sh"

if [ "$EUID" -ne 0 ]; then
    echo "[FAIL] 请使用root执行"
    exit 1
fi

echo "========================================"
echo " Transmission EE Multi-Architecture"
echo " RC6.2 Environment Setup"
echo "========================================"

architecture_info

command -v debootstrap >/dev/null || {
    echo "[FAIL] debootstrap未安装"
    exit 1
}

if [ "$BUILD_MODE" = "qemu" ]; then

    BINFMT="/proc/sys/fs/binfmt_misc/qemu-$QEMU_ARCH"

    if [ ! -r "$BINFMT" ]; then
        echo "[FAIL] QEMU binfmt未注册: $BINFMT"
        exit 1
    fi

    if ! grep -qx enabled "$BINFMT"; then
        echo "[FAIL] QEMU binfmt未启用"
        exit 1
    fi

    if ! grep -q '^flags:.*F' "$BINFMT"; then
        echo "[FAIL] binfmt缺少F标志，需检查chroot模拟器配置"
        exit 1
    fi

    echo "[OK] QEMU binfmt检查通过"
fi

if [ ! -f "$CHROOT_DIR/.rc6-bootstrap-complete" ]; then

    if [ -d "$CHROOT_DIR" ] &&
       [ -n "$(ls -A "$CHROOT_DIR")" ]; then

        echo "[FAIL] 检测到未完成的chroot目录"
        echo "$CHROOT_DIR"
        echo "请人工检查，不自动删除"
        exit 1

    fi

    mkdir -p "$CHROOT_DIR"

    if [ "$BUILD_MODE" = "native" ]; then

        debootstrap \
            --arch="$TARGET_ARCH" \
            --variant=minbase \
            --include=ca-certificates \
            bookworm \
            "$CHROOT_DIR" \
            https://deb.debian.org/debian

    else

        debootstrap \
            --arch="$TARGET_ARCH" \
            --foreign \
            --variant=minbase \
            --include=ca-certificates \
            bookworm \
            "$CHROOT_DIR" \
            https://deb.debian.org/debian

        chroot "$CHROOT_DIR" \
            /debootstrap/debootstrap --second-stage

    fi

    ACTUAL="$(chroot "$CHROOT_DIR" dpkg --print-architecture)"

    test "$ACTUAL" = "$TARGET_ARCH"

    touch "$CHROOT_DIR/.rc6-bootstrap-complete"

fi

echo "===== 验证chroot ====="

chroot "$CHROOT_DIR" uname -m

ACTUAL="$(chroot "$CHROOT_DIR" dpkg --print-architecture)"

test "$ACTUAL" = "$TARGET_ARCH"

echo "[OK] Debian architecture: $ACTUAL"

chroot "$CHROOT_DIR" cat /etc/debian_version

cat > "$CHROOT_DIR/etc/apt/sources.list" <<'SOURCES'
deb https://deb.debian.org/debian bookworm main
deb https://deb.debian.org/debian bookworm-updates main
deb https://deb.debian.org/debian-security bookworm-security main
SOURCES

cp -L /etc/resolv.conf "$CHROOT_DIR/etc/resolv.conf"

echo 'Dpkg::Use-Pty "0";' \
    > "$CHROOT_DIR/etc/apt/apt.conf.d/99-no-pty"

echo "===== 更新软件包索引 ====="

chroot "$CHROOT_DIR" apt-get update

mkdir -p \
    "$BUILD_DIR" \
    "$RUNTIME_DIR/bin" \
    "$RUNTIME_DIR/lib" \
    "$STAGING_DIR" \
    "$OUTPUT_DIR" \
    "$LOCK_DIR"

chroot "$CHROOT_DIR" dpkg-query \
    -W -f='${Package}\t${Version}\t${Architecture}\n' |
    LC_ALL=C sort > "$LOCK_DIR/bootstrap-packages.current"

echo
echo "[OK] 多架构基础环境初始化完成"
echo "目标架构: $TARGET_ARCH"
echo "构建模式: $BUILD_MODE"
echo "环境目录: $CHROOT_DIR"
