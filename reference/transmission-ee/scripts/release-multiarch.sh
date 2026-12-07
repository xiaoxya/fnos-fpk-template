#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

SOURCE="${1:?Usage: release-multiarch.sh BUILD_DIRECTORY}"

SOURCE="$(realpath "$SOURCE")"

test -f "$SOURCE/.build-complete"
test -f "$SOURCE/SHA256SUMS"

python3 - "$SOURCE" <<'PY'
import sys
import json
import hashlib
from pathlib import Path

root = Path(sys.argv[1])

reports = {}

for arch, platform in [
    ("amd64", "x86"),
    ("arm64", "arm")
]:
    p = root / f"build-info-{arch}.json"

    info = json.loads(p.read_text())

    assert info["architecture"] == arch

    expected = (
        f"transmission-ee_"
        f"{info['package_version']}_{platform}.fpk"
    )

    assert info["filename"] == expected

    fpk = root / expected

    assert hashlib.sha256(
        fpk.read_bytes()
    ).hexdigest() == info["sha256"]

    assert info["rpc_test"] == "passed"
    assert info["elf_test"] == "passed"

    reports[arch] = info

a = reports["amd64"]
b = reports["arm64"]

for key in (
    "git_commit",
    "package_version",
    "transmission",
    "trguing",
    "fnpack"
):
    assert a[key] == b[key], key

print("[OK] 双架构构建来源一致")
PY

(
    cd "$SOURCE"
    sha256sum -c SHA256SUMS
)

VERSION="$(python3 -c '
import json, sys
print(json.load(open(sys.argv[1]))["package_version"])
' "$SOURCE/build-info-amd64.json")"

DEST="$ROOT/release/transmission-ee_${VERSION}"

if [ -e "$DEST" ]; then
    echo "[FAIL] 发布目录已存在: $DEST"
    exit 1
fi

mkdir -p "$ROOT/release"

TEMP="$(mktemp -d "$ROOT/release/.rc6.XXXXXXXX")"

trap 'rm -rf "$TEMP"' EXIT

cp -a "$SOURCE/." "$TEMP/"

(
    cd "$TEMP"
    sha256sum -c SHA256SUMS
)

mv -T "$TEMP" "$DEST"

echo "[OK] 双架构发布归档完成"
echo "Release: $DEST"

ls -lh "$DEST"
