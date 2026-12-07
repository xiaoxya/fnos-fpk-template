#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

source "$ROOT/versions.env"

APP="$ROOT/package/transmission-ee/app"

TMP="$(mktemp -d)"

trap 'rm -rf "$TMP"' EXIT

unzip -q \
    "$ROOT/sources/trguing-web-${TRGUING_VERSION}.zip" \
    -d "$TMP"

INDEX="$(find "$TMP" \
    -type f -name index.html -print -quit)"

test -n "$INDEX"

WEB="$(dirname "$INDEX")"

mkdir -p "$APP/web"

rsync -a --delete "$WEB/" "$APP/web/"

test -s "$APP/web/index.html"

echo "[OK] TrguiNG Web 已集成"

LICENSE_DIR="$APP/licenses/trguing"

mkdir -p "$LICENSE_DIR"

find "$APP/web" \
    -type f \
    -name '*.LICENSE.txt' \
    -exec cp -a {} "$LICENSE_DIR/" \;

echo "[OK] TrguiNG附带版权声明已收集"
