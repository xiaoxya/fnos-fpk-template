#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

cd "$ROOT"

source "$ROOT/versions.env"

ACTION="${1:-status}"
ARCH="${2:-amd64}"

case "$ARCH" in
    x86|x86_64|amd64)
        ARCH=amd64
        ;;
    arm|aarch64|arm64)
        ARCH=arm64
        ;;
    all)
        ;;
    *)
        echo "[FAIL] 不支持的架构: $ARCH"
        exit 2
        ;;
esac

export JOBS="${JOBS:-4}"

if [ "$ARCH" = all ]; then
    "$0" "$ACTION" amd64
    "$0" "$ACTION" arm64
    exit 0
fi

export TARGET_ARCH="$ARCH"

source "$ROOT/scripts/architecture.sh"

run() {
    echo
    echo "========================================"
    echo " $*"
    echo "========================================"
    "$@"
}

echo "Transmission: $TRANSMISSION_VERSION"
echo "FPK: $PACKAGE_VERSION"
echo "Host: $HOST_ARCH"
echo "Target: $TARGET_ARCH"
echo "Mode: $BUILD_MODE"

case "$ACTION" in
    status)
        if [ "$ARCH" = amd64 ]; then
            CHROOT_DIR="$ROOT/chroot/bookworm"
            BUILD_DIR="$ROOT/build/transmission-bookworm"
            RUNTIME_DIR="$ROOT/runtime"
            STAGING_DIR="$ROOT/staging-bookworm"
            PACKAGE_DIR="$ROOT/package/transmission-ee"
            OUTPUT_DIR="$ROOT/output"
            TOOLS_DIR="$ROOT/tools"
            LOCK_DIR="$ROOT/locks"
        fi

        architecture_info
        ;;

    setup)
        if [ "$ARCH" = amd64 ]; then
            run "$ROOT/scripts/setup-env.sh"
        else
            run "$ROOT/scripts/setup-multiarch.sh"
            run "$ROOT/scripts/setup-arm64-deps.sh"
        fi
        ;;

    core)
        run "$ROOT/scripts/download.sh"

        if [ "$ARCH" = amd64 ]; then
            run "$ROOT/scripts/build-core.sh"
        else
            run "$ROOT/scripts/build-arm64-core.sh"
            run "$ROOT/scripts/collect-arm64-libs.sh"
        fi
        ;;

    test)
        if [ "$ARCH" = amd64 ]; then
            run "$ROOT/build.sh" test
            run "$ROOT/build.sh" rpc-test
        else
            run "$ROOT/scripts/test-arm64-runtime.sh"
            run "$ROOT/scripts/prepare-arm64-package.sh"
            run "$ROOT/scripts/test-arm64-rpc.sh"
        fi
        ;;

    package)
        echo "[INFO] 使用现有核心进行重新打包"

        if [ "$ARCH" = amd64 ]; then
            run "$ROOT/build.sh" package
        else
            run "$ROOT/scripts/package-arm64.sh"
        fi
        ;;

    verify)
        if [ "$ARCH" = amd64 ]; then
            FPK="$ROOT/output/transmission-ee_${PACKAGE_VERSION}_x86.fpk"
        else
            FPK="$ROOT/output/arm/transmission-ee_${PACKAGE_VERSION}_arm.fpk"
        fi

        run "$ROOT/scripts/verify-fpk.sh" "$FPK"
        ;;

    all)
        if [ "$ARCH" = amd64 ]; then
            run "$ROOT/build.sh" all
        else
            run "$ROOT/scripts/setup-multiarch.sh"
            run "$ROOT/scripts/setup-arm64-deps.sh"
            run "$ROOT/scripts/download.sh"
            run "$ROOT/scripts/build-arm64-core.sh"
            run "$ROOT/scripts/collect-arm64-libs.sh"
            run "$ROOT/scripts/build-web.sh"
            run "$ROOT/scripts/test-arm64-runtime.sh"
            run "$ROOT/scripts/package-arm64.sh"
        fi

        run "$0" verify "$ARCH"
        ;;

    *)
        echo "Usage: $0 ACTION ARCH"
        echo
        echo "Actions:"
        echo "  status"
        echo "  setup"
        echo "  core"
        echo "  test"
        echo "  package"
        echo "  verify"
        echo "  all"
        echo
        echo "Architectures: amd64 arm64 all"
        exit 2
        ;;
esac

echo
echo "[OK] $ACTION / $ARCH completed"
