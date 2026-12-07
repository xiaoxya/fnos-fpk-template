#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

source "$ROOT/versions.env"

NAME="transmission-ee_${PACKAGE_VERSION}_${PACKAGE_ARCH}"
FPK="$ROOT/output/$NAME.fpk"

test -s "$FPK"

STAMP="$(date -u +%Y%m%d-%H%M%S)"

DEST="$ROOT/releases/${PACKAGE_VERSION}/${STAMP}"

mkdir -p "$DEST"

cp -a "$FPK" "$DEST/"

cp -a \
    "$ROOT/README.md" \
    "$ROOT/CHANGELOG.md" \
    "$ROOT/versions.env" \
    "$DEST/"

cp -a "$ROOT/locks" "$DEST/"

export RELEASE_DIR="$DEST"
export PACKAGE_VERSION PACKAGE_ARCH
export TRANSMISSION_VERSION TRGUING_VERSION
export RELEASE_CHANNEL FNPACK_VERSION

python3 - <<'PY'
import os
import json
import subprocess
from pathlib import Path
from datetime import datetime, timezone

dest = Path(os.environ["RELEASE_DIR"])

def git_commit():
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL
        ).strip()
    except Exception:
        return None

metadata = {
    "package": "transmission-ee",
    "version": os.environ["PACKAGE_VERSION"],
    "architecture": os.environ["PACKAGE_ARCH"],
    "transmission": os.environ["TRANSMISSION_VERSION"],
    "trguing": os.environ["TRGUING_VERSION"],
    "fnpack": os.environ["FNPACK_VERSION"],
    "channel": os.environ["RELEASE_CHANNEL"],
    "signed": False,
    "git_commit": git_commit(),
    "archived_at": datetime.now(
        timezone.utc
    ).isoformat()
}

(dest / "build-info.json").write_text(
    json.dumps(metadata, indent=4) + "\n"
)
PY

cd "$DEST"

find . -type f \
    ! -name SHA256SUMS \
    -print0 |
    sort -z |
    xargs -0 sha256sum > SHA256SUMS

sha256sum -c SHA256SUMS

echo
echo "===== 发布归档完成 ====="
echo "$DEST"

ls -lh
