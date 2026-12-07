#!/bin/bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

SOURCE="$ROOT/templates/fnos-fpk-gateway/scripts"

MODE="${1:?Usage: sync-gateway-schema.sh install|check APP_DIR}"
APP="${2:?Missing application directory}"

case "$MODE" in
    install|check) ;;
    *)
        echo "[FAIL] Unsupported synchronization mode" >&2
        exit 2
        ;;
esac

[[ -d "$APP" && ! -L "$APP" ]]
[[ -d "$APP/bin" && ! -L "$APP/bin" ]]

APP="$(realpath "$APP")"

FILES=(
    config-schema.py
    config-schema-v2.py
    config-compat.py
    gateway-settings-v2.py
)

# Validate all sources before installing any file.

for NAME in "${FILES[@]}"; do

    [[ -f "$SOURCE/$NAME" ]]
    [[ ! -L "$SOURCE/$NAME" ]]
    [[ -s "$SOURCE/$NAME" ]]

    if [[ -e "$APP/bin/$NAME" || -L "$APP/bin/$NAME" ]]; then

        [[ -f "$APP/bin/$NAME" ]]
        [[ ! -L "$APP/bin/$NAME" ]]

    fi

done

TEMP=""

cleanup() {

    if [[ -n "$TEMP" ]]; then
        rm -f -- "$TEMP"
    fi
}

trap cleanup EXIT

if [[ "$MODE" == "install" ]]; then

    for NAME in "${FILES[@]}"; do

        TEMP="$(mktemp "$APP/bin/.schema-sync.XXXXXXXX")"

        install -m 755 \
            "$SOURCE/$NAME" \
            "$TEMP"

        cmp -s "$SOURCE/$NAME" "$TEMP"

        mv -fT -- \
            "$TEMP" \
            "$APP/bin/$NAME"

        TEMP=""

    done

fi

for NAME in "${FILES[@]}"; do

    [[ -f "$APP/bin/$NAME" ]]
    [[ ! -L "$APP/bin/$NAME" ]]
    [[ -x "$APP/bin/$NAME" ]]

    cmp -s \
        "$SOURCE/$NAME" \
        "$APP/bin/$NAME"

    echo "[OK] Schema dependency: $NAME"

done

# Verify all three modules load correctly using only
# the Python files placed in the application directory.

env -i \
    PATH="/usr/bin:/bin" \
    LANG="C.UTF-8" \
    /usr/bin/python3 -I - "$APP/bin" <<'PYTHON'
import ast
import runpy
import sys

from pathlib import Path

base = Path(sys.argv[1])

for name in (
    "config-schema.py",
    "config-schema-v2.py",
    "config-compat.py",
    "gateway-settings-v2.py",
):

    path = base / name

    ast.parse(path.read_text())

compat = runpy.run_path(
    str(base / "config-compat.py")
)

assert (
    compat["ConfigError"]
    is compat["V1"]["ConfigError"]
    is compat["V2"]["ConfigError"]
)

assert callable(
    compat["runtime_projection"]
)

engine = runpy.run_path(
    str(base / "gateway-settings-v2.py")
)

assert callable(engine["create_plan"])

print("[OK] Standalone Schema dependency chain")
PYTHON

echo "[OK] Gateway Schema synchronization: $MODE"
