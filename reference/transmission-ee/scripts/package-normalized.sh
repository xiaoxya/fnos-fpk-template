#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

source "$ROOT/versions.env"

export SOURCE_DATE_EPOCH
export TZ=UTC
export LC_ALL=C

NAME="transmission-ee_${PACKAGE_VERSION}_${PACKAGE_ARCH}"

SOURCE="$ROOT/output/$NAME.fpk"

DEST="$ROOT/output/normalized"

TARGET="$DEST/${NAME}_normalized.fpk"

test -s "$SOURCE"

mkdir -p "$DEST"

(
    cd "$ROOT/output"
    sha256sum -c "$NAME.fpk.sha256"
)

TEMP="$(mktemp -d "$DEST/.normalize.XXXXXX")"

trap 'rm -rf "$TEMP"' EXIT

python3 "$ROOT/scripts/normalize-fpk.py" \
    "$SOURCE" \
    "$TEMP/package.fpk" \
    --epoch "$SOURCE_DATE_EPOCH" \
    --unsigned

if [ -e "$TARGET" ]; then

    if cmp -s "$TEMP/package.fpk" "$TARGET"; then
        echo "[OK] 已有标准化FPK完全一致"
    else
        echo "[FAIL] 新旧标准化FPK不同，请先归档旧版本"
        exit 1
    fi

else

    ln "$TEMP/package.fpk" "$TARGET"

fi

(
    cd "$DEST"

    FILE="$(basename "$TARGET")"

    sha256sum "$FILE" > "$TEMP/checksum"

    mv "$TEMP/checksum" "$FILE.sha256"

    sha256sum -c "$FILE.sha256"
)

echo "[OK] 标准化FPK生成完成"
echo "官方原始包: $SOURCE"
echo "标准化测试包: $TARGET"
