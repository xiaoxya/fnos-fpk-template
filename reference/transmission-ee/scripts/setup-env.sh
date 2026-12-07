#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CHROOT="$ROOT/chroot/bookworm"

source "$ROOT/versions.env"

export DEBIAN_FRONTEND=noninteractive

if [ "$EUID" -ne 0 ]; then
    echo "[FAIL] 请使用root或sudo执行"
    exit 1
fi

source /etc/os-release

case "${ID}:${VERSION_ID}" in
    debian:12|debian:13)
        ;;
    *)
        echo "[FAIL] 当前仅支持Debian 12/13构建宿主"
        exit 1
        ;;
esac

if [ "$(dpkg --print-architecture)" != "amd64" ]; then
    echo "[FAIL] 当前仅支持amd64"
    exit 1
fi

echo "===== 安装宿主构建依赖 ====="

apt-get update

apt-get install -y \
    ca-certificates \
    curl \
    git \
    wget \
    debootstrap \
    debian-archive-keyring \
    python3 \
    python3-venv \
    jq \
    rsync \
    unzip \
    xz-utils \
    tar \
    gzip \
    file \
    binutils \
    util-linux \
    patchelf \
    imagemagick

# RC7 Gateway build dependency.
if ! command -v go >/dev/null 2>&1; then
    apt-get install -y golang-go
fi

go version

python3 - <<'GO_VERSION_CHECK'
import re
import subprocess

raw = subprocess.check_output(
    ["go", "version"],
    text=True
)

m = re.search(r"go(\d+)\.(\d+)", raw)

if not m or tuple(map(int, m.groups())) < (1, 20):
    raise SystemExit(
        "[FAIL] Gateway requires Go >= 1.20. "
        "Install a compatible Go toolchain on this host."
    )
GO_VERSION_CHECK


mkdir -p \
    "$ROOT/chroot" \
    "$ROOT/locks" \
    "$ROOT/tools" \
    "$ROOT/output" \
    "$ROOT/logs"

"$ROOT/scripts/setup-fnpack.sh"

echo "===== 校验fnpack ====="

test -x "$ROOT/tools/fnpack"
test -f "$ROOT/locks/fnpack.sha256"

(
    cd "$ROOT/tools"
    sha256sum -c ../locks/fnpack.sha256
)

echo "===== 初始化Debian 12环境 ====="

if [ ! -x "$CHROOT/bin/bash" ]; then

    mkdir -p "$CHROOT"

    debootstrap \
        --arch=amd64 \
        --variant=minbase \
        --include=ca-certificates \
        bookworm \
        "$CHROOT" \
        https://deb.debian.org/debian

fi

if [ -L "$CHROOT/etc/resolv.conf" ]; then
    rm -f "$CHROOT/etc/resolv.conf"
fi

cp -L /etc/resolv.conf "$CHROOT/etc/resolv.conf"

echo "===== 检查编译环境 ====="

chroot "$CHROOT" /bin/bash -c '
    source /etc/os-release
    test "$ID" = debian
    test "$VERSION_CODENAME" = bookworm
    test "$(dpkg --print-architecture)" = amd64
'

echo "===== 配置Debian 12完整软件源 ====="

cat > "$CHROOT/etc/apt/sources.list" <<'APT_SOURCES'
deb https://deb.debian.org/debian bookworm main
deb https://deb.debian.org/debian bookworm-updates main
deb https://deb.debian.org/debian-security bookworm-security main
APT_SOURCES

echo "===== 安装核心编译依赖 ====="

chroot "$CHROOT" /bin/bash -s <<'CHROOT_SCRIPT'
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive

# Disable APT pseudo-terminal inside the build chroot.
mkdir -p /etc/apt/apt.conf.d
printf 'Dpkg::Use-Pty "0";\n' \
    > /etc/apt/apt.conf.d/99-build-no-pty


apt-get update

apt-get install -y \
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

CHROOT_SCRIPT

echo "===== 保存编译环境清单 ====="

chroot "$CHROOT" dpkg-query \
    -W -f='${binary:Package}\t${Version}\n' |
    LC_ALL=C sort > "$ROOT/locks/bookworm-packages.current"

if [ -f "$ROOT/locks/bookworm-packages.lock" ]; then

    if cmp -s \
        "$ROOT/locks/bookworm-packages.lock" \
        "$ROOT/locks/bookworm-packages.current"
    then
        echo "[OK] 编译环境与基线一致"
    else
        echo "[WARN] 编译环境与原基线存在版本差异"

        diff -u \
            "$ROOT/locks/bookworm-packages.lock" \
            "$ROOT/locks/bookworm-packages.current" || true

        if [ "${STRICT_ENV:-0}" = "1" ]; then
            echo "[FAIL] 严格构建模式拒绝环境版本变化"
            exit 1
        fi
    fi

else

    cp \
        "$ROOT/locks/bookworm-packages.current" \
        "$ROOT/locks/bookworm-packages.lock"

fi

echo "[OK] 构建环境初始化完成"


# RC5 UI dependency
bash "$(dirname "$0")/setup-ui.sh"
