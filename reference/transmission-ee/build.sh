#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"

source "$ROOT/versions.env"

export ROOT
export TRANSMISSION_VERSION
export SOURCE_DATE_EPOCH

export PATH="$ROOT/tools:$PATH"
export TZ=UTC
export LC_ALL=C

MODE="${1:-package}"

if [ "$MODE" = "all" ] ||
   [ "$MODE" = "setup" ] ||
   [ "$MODE" = "core" ]; then

    if [ "$EUID" -ne 0 ]; then
        echo "请使用sudo $0 $MODE"
        exit 1
    fi

fi

mkdir -p "$ROOT/logs"

# RC5-INTERACTIVE-LOGGING
# 交互式操作直接连接终端，其他任务保留日志。
case "${1:-all}" in
    version|update|rollback|architecture)
        ;;
    *)
        exec > >(tee -a \
            "$ROOT/logs/build-$(date +%Y%m%d-%H%M%S).log") 2>&1
        ;;
esac

run() {
    echo
    echo "========================================"
    echo " $*"
    echo "========================================"
    "$@"
}

rpc_test() {

    local chroot="$ROOT/chroot/bookworm"

    test -x "$chroot/bin/bash"

    mkdir -p "$chroot/workspace"

    if mountpoint -q "$chroot/workspace"; then

        chroot "$chroot" \
            /usr/bin/env \
            TRANSMISSION_VERSION="$TRANSMISSION_VERSION" \
            python3 /workspace/scripts/test-rpc.py

    else

        (
            mount --bind "$ROOT" "$chroot/workspace"

            trap 'umount "$chroot/workspace"' EXIT

            chroot "$chroot" \
                /usr/bin/env \
                TRANSMISSION_VERSION="$TRANSMISSION_VERSION" \
                python3 /workspace/scripts/test-rpc.py
        )

    fi

}

package() {

    (
        cd "$ROOT/tools"
        sha256sum -c ../locks/fnpack.sha256
    )

    run "$ROOT/scripts/check.sh"

    run "$ROOT/scripts/package-original.sh"

}

case "$MODE" in

    # RC6 ISOLATED BUILD

    rebuild-all)
        "$ROOT/scripts/build-isolated-multiarch.sh" all
        ;;

    rebuild-arch)
        "$ROOT/scripts/build-isolated-multiarch.sh" "${2:-amd64}"
        ;;

    release-all)
        "$ROOT/scripts/release-multiarch.sh" "${2:?Missing build directory}"
        ;;


    # RC6 MULTIARCH ENTRY

    architecture)
        python3 "$ROOT/scripts/multiarch-ui.py"
        ;;

    multiarch)
        "$ROOT/scripts/multiarch-build.sh" "${@:2}"
        ;;


    version)
        python3 "$ROOT/scripts/version-manager.py" menu
        ;;

    check-update)
        python3 "$ROOT/scripts/version-manager.py" check-update
        ;;

    update)
        case "${2:-menu}" in
            core)
                python3 "$ROOT/scripts/version-manager.py" update-core
                ;;
            web)
                python3 "$ROOT/scripts/version-manager.py" update-web
                ;;
            fnpack)
                python3 "$ROOT/scripts/version-manager.py" update-fnpack
                ;;
            menu)
                python3 "$ROOT/scripts/version-manager.py" menu
                ;;
            *)
                echo "用法: $0 update [core|web|fnpack]"
                exit 2
                ;;
        esac
        ;;

    history)
        python3 "$ROOT/scripts/version-manager.py" history
        ;;

    rollback)
        python3 "$ROOT/scripts/version-manager.py" rollback
        ;;

    validate-version)
        python3 "$ROOT/scripts/version-manager.py" validate
        ;;

    rebuild)
        python3 "$ROOT/scripts/version-manager.py" build
        ;;


    setup)
        run "$ROOT/scripts/setup-env.sh"
        ;;

    download)
        run "$ROOT/scripts/download.sh"
        ;;

    core)
        run "$ROOT/scripts/download.sh"
        run "$ROOT/scripts/build-core.sh"
        ;;

    web)
        run "$ROOT/scripts/download.sh"
        run "$ROOT/scripts/build-web.sh"
        ;;

    test)
        run "$ROOT/scripts/check.sh"
        ;;

    rpc-test)
        rpc_test
        ;;

    package)
        package
        ;;

    all)
        run "$ROOT/scripts/setup-env.sh"
        run "$ROOT/scripts/download.sh"
        run "$ROOT/scripts/build-core.sh"
        run "$ROOT/scripts/build-web.sh"
        run "$ROOT/scripts/check.sh"
        rpc_test
        package
        ;;

    normalize)
        run "$ROOT/scripts/package-normalized.sh"
        ;;

    reproducible)
        run "$ROOT/scripts/test-reproducible.sh" "${@:2}"
        ;;

    release)
        run "$ROOT/scripts/release.sh"
        ;;

    status)

        echo "Transmission: $TRANSMISSION_VERSION"
        echo "TrguiNG: $TRGUING_VERSION"
        echo "FPK: $PACKAGE_VERSION"
        echo "Architecture: $PACKAGE_ARCH"
        echo "Channel: $RELEASE_CHANNEL"

        ls -lh "$ROOT/output"
        ;;

    *)

        echo "用法: $0 [MODE]"
        echo
        echo "setup     初始化构建环境"
        echo "download  下载上游资源"
        echo "core      编译Transmission"
        echo "web       集成Web前端"
        echo "test      静态检查"
        echo "rpc-test  RPC运行测试"
        echo "package   重新打包"
        echo "all       完整构建"
        echo "release   生成发布归档"
        echo "status    查看项目状态"


        echo "version           交互式版本管理"
        echo "check-update      检查上游更新"
        echo "update core       更新Transmission"
        echo "update web        更新TrguiNG"
        echo "update fnpack     更新fnpack"
        echo "history           查看更新历史"
        echo "rollback          恢复历史配置"
        echo "validate-version  校验版本配置"
        echo "rebuild           独立无缓存构建"

        exit 1
        ;;

esac

echo
echo "[OK] $MODE 执行完成"
