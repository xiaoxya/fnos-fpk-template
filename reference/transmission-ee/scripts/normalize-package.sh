#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

source "$ROOT/versions.env"

PACKAGE="${1:-$ROOT/package/transmission-ee}"

test -f "$PACKAGE/manifest"
test -d "$PACKAGE/app"
test -d "$PACKAGE/cmd"

if [ "$EUID" -ne 0 ]; then
    echo "[FAIL] 请使用root执行元数据标准化"
    exit 1
fi

export TZ=UTC
export LC_ALL=C

echo "===== 标准化文件所有者 ====="

chown -hR 0:0 "$PACKAGE"

echo "===== 标准化目录权限 ====="

find "$PACKAGE" -type d \
    -exec chmod 755 {} +

echo "===== 标准化普通文件权限 ====="

# 保留文件原有的可执行属性。
find "$PACKAGE" -type f ! -perm /111 \
    -exec chmod 644 {} +

find "$PACKAGE" -type f -perm /111 \
    -exec chmod 755 {} +

echo "===== 标准化文件时间戳 ====="

find "$PACKAGE" -depth \
    -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} +

echo "===== 标准化结果 ====="

echo "SOURCE_DATE_EPOCH=$SOURCE_DATE_EPOCH"

date -u -d "@$SOURCE_DATE_EPOCH"

echo "[OK] 打包目录元数据标准化完成"
