#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

TARGET="$ROOT/tools/fnpack"
LOCK="$ROOT/locks/fnpack.sha256"
URL_FILE="$ROOT/locks/fnpack.url"

mkdir -p "$ROOT/tools"

test "$(uname -m)" = x86_64
test -s "$LOCK"

EXPECTED="$(awk 'NR==1 {print $1}' "$LOCK")"

[[ "$EXPECTED" =~ ^[a-fA-F0-9]{64}$ ]]

verify() {
    local file="$1"

    [ -f "$file" ] || return 1

    printf '%s  %s\n' "$EXPECTED" "$file" |
        sha256sum -c -
}

if verify "$TARGET"; then
    chmod 755 "$TARGET"
    echo "[OK] fnpack缓存校验通过"
    exit 0
fi

TEMP="$(mktemp "$ROOT/tools/.fnpack.XXXXXX")"

trap 'rm -f "$TEMP"' EXIT

if [ -n "${FNPACK_FILE:-}" ]; then

    verify "$FNPACK_FILE"

    cp "$FNPACK_FILE" "$TEMP"

elif SYSTEM="$(command -v fnpack)" &&
     verify "$SYSTEM"; then

    cp "$SYSTEM" "$TEMP"

else

    if [ ! -s "$URL_FILE" ]; then

        echo "[FAIL] 缺少fnpack官方下载地址"

        echo "请通过 ./build.sh version 配置"

        exit 1

    fi

    URL="$(head -n 1 "$URL_FILE")"

    curl -fL \
        --proto '=https' \
        --proto-redir '=https' \
        --retry 3 \
        --connect-timeout 20 \
        --max-time 300 \
        -o "$TEMP" \
        "$URL"

fi

verify "$TEMP"

chmod 755 "$TEMP"

mv -f "$TEMP" "$TARGET"

echo "[OK] fnpack自动获取完成"
