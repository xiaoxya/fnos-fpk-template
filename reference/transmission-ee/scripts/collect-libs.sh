#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

BIN="${RUNTIME_BASE:-$ROOT/runtime}/bin"
LIB="${RUNTIME_BASE:-$ROOT/runtime}/lib"
LICENSE="${RUNTIME_BASE:-$ROOT/runtime}/licenses/libraries"

mkdir -p "$BIN" "$LIB" "$LICENSE"

find "$LICENSE" -maxdepth 1 -type f -delete

unset LD_LIBRARY_PATH LD_PRELOAD

find "$LIB" -maxdepth 1 \
    \( -type f -o -type l \) -delete

echo "===== 收集运行库 ====="

python3 - "$BIN" "$LIB" "$LICENSE" <<'PY'
import os
import re
import sys
import shutil
import subprocess
from pathlib import Path

bin_dir = Path(sys.argv[1])
lib_dir = Path(sys.argv[2])
license_dir = Path(sys.argv[3])

skip = re.compile(
    r"^(linux-vdso|ld-linux|"
    r"lib(c|m|pthread|dl|rt|resolv|"
    r"util|anl|BrokenLocale|nss_[^.]*)\.so)"
)

binaries = sorted(bin_dir.glob("transmission-*"))

if not binaries:
    raise SystemExit("[FAIL] 没有Transmission二进制")

collected = {}

for binary in binaries:

    output = subprocess.check_output(
        ["ldd", str(binary)],
        text=True
    )

    if "not found" in output:
        raise SystemExit(output)

    for line in output.splitlines():

        match = re.match(
            r"\s*(\S+)\s+=>\s+(/\S+)",
            line
        )

        if not match:
            continue

        soname, source = match.groups()

        if skip.match(soname):
            continue

        real = Path(source).resolve()

        if soname in collected:
            if collected[soname] != real:
                raise SystemExit(
                    f"运行库名称冲突: {soname}"
                )
            continue

        target = lib_dir / soname

        shutil.copy2(real, target)

        collected[soname] = real

        print("[OK]", soname)

        result = subprocess.run(
            ["dpkg-query", "-S", source],
            text=True,
            capture_output=True
        )

        if result.returncode != 0:
            result = subprocess.run(
                ["dpkg-query", "-S", str(real)],
                text=True,
                capture_output=True
            )

        if result.returncode == 0:
            package = result.stdout.split(": ", 1)[0]
            package = package.split(":", 1)[0]

            copyright = (
                Path("/usr/share/doc")
                / package
                / "copyright"
            )

            if copyright.is_file():
                shutil.copy2(
                    copyright,
                    license_dir / f"{package}.txt"
                )

print("共收集", len(collected), "个动态库")
PY

echo "===== 设置相对RPATH ====="

for F in "$BIN"/transmission-*; do

    patchelf --set-rpath \
        '$ORIGIN/../lib' "$F"

    echo "[OK] $(basename "$F")"

done

for F in "$LIB"/*; do

    [ -f "$F" ] || continue

    patchelf --set-rpath \
        '$ORIGIN' "$F"

done

echo "===== 检查动态库依赖 ====="

for F in "$BIN"/transmission-* "$LIB"/*; do

    [ -f "$F" ] || continue

    OUTPUT="$(ldd "$F")"

    if grep -q 'not found' <<< "$OUTPUT"; then
        echo "[FAIL] $F"
        echo "$OUTPUT"
        exit 1
    fi

done

echo "===== 核心版本 ====="

"$BIN/transmission-daemon" --version

echo "===== 动态库大小 ====="

du -sh "$BIN" "$LIB"

echo "[OK] 动态库收集完成"
