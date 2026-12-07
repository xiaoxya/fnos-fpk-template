#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

source "$ROOT/versions.env"

mkdir -p "$ROOT/sources"

cd "$ROOT/sources"

download() {
    local file="$1"
    local url="$2"
    local hash="$3"

    if [ -f "$file" ] &&
       printf '%s  %s\n' "$hash" "$file" |
       sha256sum -c -
    then
        echo "[SKIP] $file 已存在且校验通过"
        return
    fi

    curl -fL --retry 3 \
        --connect-timeout 15 \
        -o "$file.part" "$url"

    printf '%s  %s\n' "$hash" "$file.part" |
        sha256sum -c -

    mv "$file.part" "$file"
}

download \
    "transmission-${TRANSMISSION_VERSION}.tar.xz" \
    "https://github.com/transmission/transmission/releases/download/${TRANSMISSION_VERSION}/transmission-${TRANSMISSION_VERSION}.tar.xz" \
    "$TRANSMISSION_SHA256"

download \
    "trguing-web-${TRGUING_VERSION}.zip" \
    "https://github.com/ManuZhu0728/TrguiNG/releases/download/${TRGUING_VERSION}/trguing-web-${TRGUING_VERSION}.zip" \
    "$TRGUING_SHA256"
