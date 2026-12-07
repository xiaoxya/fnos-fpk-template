#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

source "$ROOT/versions.env"

check_release() {

    local name="$1"
    local repo="$2"
    local current="$3"
    local latest

    if ! latest="$(curl -fsSL \
        --connect-timeout 15 \
        --max-time 30 \
        "https://api.github.com/repos/$repo/releases/latest" |
        python3 -c '
import json, sys
print(json.load(sys.stdin)["tag_name"])
')"; then

        echo "[WARN] $name 版本查询失败"

        return 0
    fi

    echo
    echo "组件: $name"
    echo "当前版本: $current"
    echo "上游Release: $latest"

    if [ "${current#v}" = "${latest#v}" ]; then
        echo "状态: 版本一致"
    else
        echo "状态: 存在版本差异，请检查更新日志"
    fi

}

echo "===== Transmission EE 上游检查 ====="

check_release \
    "Transmission" \
    "transmission/transmission" \
    "$TRANSMISSION_VERSION"

check_release \
    "TrguiNG EE" \
    "ManuZhu0728/TrguiNG" \
    "$TRGUING_VERSION"

echo
echo "fnpack当前版本: $FNPACK_VERSION"
echo "请在飞牛开发者平台检查fnpack更新"
echo "本次检查不会修改任何版本配置"
