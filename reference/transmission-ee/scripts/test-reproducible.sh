#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

source "$ROOT/versions.env"

export SOURCE_DATE_EPOCH
export TZ=UTC
export LC_ALL=C

if [ "$#" -ne 2 ]; then

    echo "用法: $0 Build-A.fpk Build-B.fpk"

    exit 2

fi

A="$(realpath "$1")"
B="$(realpath "$2")"

test -s "$A"
test -s "$B"

mkdir -p "$ROOT/logs"

WORK="$(mktemp -d "$ROOT/logs/reproducible.XXXXXX")"

echo "测试目录: $WORK"

normalize() {

    python3 "$ROOT/scripts/normalize-fpk.py" \
        "$1" "$2" \
        --epoch "$SOURCE_DATE_EPOCH" \
        --unsigned

}

echo "===== 标准化A ====="

normalize "$A" "$WORK/A.fpk"

echo "===== 标准化B ====="

normalize "$B" "$WORK/B.fpk"

if ! cmp -s "$WORK/A.fpk" "$WORK/B.fpk"; then

    python3 "$ROOT/scripts/compare-fpk.py" \
        "$WORK/A.fpk" "$WORK/B.fpk"

    echo "[FAIL] 字节级一致性测试失败"

    exit 1

fi

echo "[OK] 字节级一致性测试通过"

echo "===== 幂等性测试 ====="

normalize "$WORK/A.fpk" "$WORK/A-repeat.fpk"

cmp "$WORK/A.fpk" "$WORK/A-repeat.fpk"

echo "[OK] 幂等性测试通过"

(
    cd "$WORK"

    sha256sum A.fpk B.fpk A-repeat.fpk > SHA256SUMS

    sha256sum -c SHA256SUMS
)

echo "[OK] 可复现性测试全部通过"

echo "报告目录: $WORK"
