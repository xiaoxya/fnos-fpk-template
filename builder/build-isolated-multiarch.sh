#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

cd "$ROOT"

source "$ROOT/versions.env"

export JOBS="${JOBS:-4}"

ARCH="${1:-all}"

case "$ARCH" in
    amd64|arm64|all) ;;
    *)
        echo "[FAIL] Unsupported architecture"
        exit 2
        ;;
esac

test "$EUID" -eq 0

if [ "$(dpkg --print-architecture)" != amd64 ]; then
    echo "[FAIL] 当前独立构建引擎要求AMD64宿主"
    exit 1
fi

if [ -n "$(git status --porcelain)" ]; then
    echo "[FAIL] Git工作区存在未提交修改"
    echo "请先提交当前工程，再执行独立构建"
    exit 1
fi

COMMIT="$(git rev-parse HEAD)"

mkdir -p "$ROOT/logs"

exec 9>"$ROOT/logs/isolated-build.lock"

flock -n 9 || {
    echo "[FAIL] 已有独立构建任务正在执行"
    exit 1
}

BASE="$(dirname "$ROOT")"

WORK="$(mktemp -d \
    "$BASE/transmission-rc6-${PACKAGE_VERSION}.XXXXXXXX")"

DEST="$ROOT/output/multiarch-builds/$(basename "$WORK")"

mkdir -p "$DEST"

echo "========================================"
echo " Transmission EE RC6 Isolated Build"
echo "========================================"
echo "Commit: $COMMIT"
echo "Version: $PACKAGE_VERSION"
echo "Architecture: $ARCH"
echo "Jobs: $JOBS"
echo "Workspace: $WORK"
echo "Output: $DEST"

test -x "$ROOT/tools/fnpack"

(
    cd "$ROOT/tools"
    sha256sum -c ../locks/fnpack.sha256
)

build_arch() {

    local target="$1"
    local platform
    local project="$WORK/$target"
    local started
    local fpk
    local name

    started="$(date +%s)"

    case "$target" in
        amd64) platform=x86 ;;
        arm64) platform=arm ;;
    esac

    mkdir -p "$project"

    echo "===== Prepare $target Workspace ====="

    git -C "$ROOT" archive "$COMMIT" |
        tar -xf - -C "$project"

    mkdir -p \
        "$project/sources" \
        "$project/tools" \
        "$project/output"

    cp -a "$ROOT/tools/fnpack" \
        "$project/tools/fnpack"

    cp -a \
        "$ROOT/sources/transmission-${TRANSMISSION_VERSION}.tar.xz" \
        "$project/sources/"

    cp -a \
        "$ROOT/sources/trguing-web-${TRGUING_VERSION}.zip" \
        "$project/sources/"

    (
        cd "$project"

        printf '%s  %s\n' \
            "$TRANSMISSION_SHA256" \
            "sources/transmission-${TRANSMISSION_VERSION}.tar.xz" |
            sha256sum -c -

        printf '%s  %s\n' \
            "$TRGUING_SHA256" \
            "sources/trguing-web-${TRGUING_VERSION}.zip" |
            sha256sum -c -

        export JOBS

        bash ./build.sh multiarch all "$target"

    ) 2>&1 | tee "$DEST/build-${target}.log"

    name="transmission-ee_${PACKAGE_VERSION}_${platform}.fpk"

    if [ "$target" = amd64 ]; then
        fpk="$project/output/$name"
    else
        fpk="$project/output/arm/$name"
    fi

    test -s "$fpk"

    "$project/scripts/verify-fpk.sh" "$fpk"

    install -m 644 "$fpk" "$DEST/$name"

    mkdir -p "$DEST/locks/$target"

    if [ "$target" = amd64 ]; then
        find "$project/locks" \
            -maxdepth 1 -type f \
            -exec cp {} "$DEST/locks/$target/" \;
    else
        cp -a "$project/locks/arm64/." \
            "$DEST/locks/$target/"
    fi

    python3 - \
        "$DEST" "$target" "$name" \
        "$COMMIT" "$started" \
        "$TRANSMISSION_VERSION" \
        "$TRGUING_VERSION" \
        "$FNPACK_VERSION" \
        "$PACKAGE_VERSION" <<'PY'
import sys
import json
import time
import hashlib
from pathlib import Path
from datetime import datetime, timezone

(
    dest, arch, name, commit, started,
    core, web, fnpack, version
) = sys.argv[1:]

dest = Path(dest)
fpk = dest / name

info = {
    "architecture": arch,
    "build_host": "amd64",
    "build_mode": (
        "native" if arch == "amd64" else "qemu"
    ),
    "git_commit": commit,
    "transmission": core,
    "trguing": web,
    "fnpack": fnpack,
    "package_version": version,
    "filename": name,
    "size_bytes": fpk.stat().st_size,
    "sha256": hashlib.sha256(
        fpk.read_bytes()
    ).hexdigest(),
    "duration_seconds": int(time.time()) - int(started),
    "completed_at": datetime.now(
        timezone.utc
    ).isoformat(),
    "rpc_test": "passed",
    "elf_test": "passed",
    "signature": "unsigned",
    "native_fnos_test": "pending"
}

(dest / f"build-info-{arch}.json").write_text(
    json.dumps(
        info,
        indent=2,
        ensure_ascii=False
    ) + "\n"
)

print("[OK] Build report:", arch)
PY

    echo "[OK] Isolated build completed: $target"
}

case "$ARCH" in
    amd64)
        build_arch amd64
        ;;
    arm64)
        build_arch arm64
        ;;
    all)
        build_arch amd64
        build_arch arm64
        ;;
esac

git -C "$ROOT" show "$COMMIT:versions.env" \
    > "$DEST/versions.env"

for F in README.md CHANGELOG.md; do
    if git -C "$ROOT" cat-file -e "$COMMIT:$F" 2>/dev/null; then
        git -C "$ROOT" show "$COMMIT:$F" > "$DEST/$F"
    fi
done

(
    cd "$DEST"

    sha256sum -- *.fpk > SHA256SUMS

    sha256sum -c SHA256SUMS
)

touch "$DEST/.build-complete"

echo
echo "========================================"
echo " Isolated Build Completed"
echo "========================================"

ls -lh "$DEST"

echo "Commit: $COMMIT"
echo "Workspace: $WORK"
echo "Output: $DEST"
