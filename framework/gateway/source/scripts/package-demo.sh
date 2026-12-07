#!/bin/bash

set -euo pipefail

MODULE="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(cd "$MODULE/../.." && pwd)"

FNPACK="$ROOT/tools/fnpack"

SOURCE="$MODULE/examples/demo"

APP="fnos-gateway-demo"
VERSION="1.0.0-1"

ARCH="${1:-all}"

case "$ARCH" in
    amd64|arm64|all) ;;
    *) echo "Usage: $0 [amd64|arm64|all]"; exit 2 ;;
esac

test -x "$FNPACK"

(
    cd "$ROOT/tools"
    sha256sum -c ../locks/fnpack.sha256
)

WORK="$(mktemp -d /tmp/gwdemo.XXXXXXXX)"
OUTPUT="$MODULE/dist/demo"

mkdir -p "$OUTPUT"

cleanup() {

    local rc=$?

    if [ "$rc" -eq 0 ]; then
        rm -rf -- "$WORK"
    else
        echo "[INFO] Build directory retained: $WORK"
    fi
}

trap cleanup EXIT

build_arch() {

    local arch="$1"
    local platform
    local base
    local target
    local binary
    local artifact
    local destination

    case "$arch" in
        amd64) platform=x86 ;;
        arm64) platform=arm ;;
        *) return 2 ;;
    esac

    base="$WORK/$arch"

    mkdir -p "$base"

    binary="$base/fnos-fpk-gateway"

    echo "===== Compile Gateway: $arch ====="

    (
        cd "$MODULE"

        CGO_ENABLED=0 \
        GOOS=linux \
        GOARCH="$arch" \
        go build \
            -trimpath \
            -ldflags="-s -w -buildid=" \
            -o "$binary" \
            ./cmd/gateway
    )

    file "$binary"

    echo "===== Generate Safe Configuration ====="

    python3 "$MODULE/scripts/integrate.py" \
        generate \
        --appname "$APP" \
        --title "fnOS Gateway Demo" \
        --port 8080 \
        --output "$base/scaffold"

    echo "===== Prepare Native FPK Structure ====="

    (
        cd "$base"
        "$FNPACK" create "$APP"
    )

    test -d "$base/$APP"

    cp -a "$SOURCE/." "$base/$APP/"

    sed -i \
        "s/^platform = .*/platform = $platform/" \
        "$base/$APP/manifest"

    # The demo template owns its directory.
    # Remove fnpack's default UI placeholder only.

    rm -f "$base/$APP/app/ui/config"

    echo "===== Integrate Runtime Components ====="

    target="$base/integrated"

    python3 "$MODULE/scripts/integrate.py" \
        integrate "$base/$APP" \
        --config "$base/scaffold/gateway.json" \
        --binary "$binary" \
        --output "$target"

    python3 "$MODULE/scripts/integrate.py" \
        verify-integration "$target"

    echo "===== Generate Native Entry ====="

    python3 "$MODULE/scripts/native-integration.py" \
        --config "$base/scaffold/gateway.json" \
        --reference-ui \
        "$ROOT/package/transmission-ee/app/ui/config" \
        --output "$base/native"

    install -m 755 \
        "$base/native/app/bin/gateway-init.py" \
        "$target/app/bin/gateway-init.py"

    install -m 755 \
        "$base/native/app/bin/gateway-hook" \
        "$target/app/bin/gateway-hook"

    mkdir -p "$target/app/ui"

    install -m 644 \
        "$base/native/app/ui/config" \
        "$target/app/ui/config"

    python3 - "$target/app/ui/config" <<'PY'
import json
import sys

from pathlib import Path

path = Path(sys.argv[1])

data = json.loads(path.read_text())

data[".url"]["fnos-gateway-demo.Application"][
    "icon"
] = "images/icon_{0}.png"

path.write_text(
    json.dumps(
        data,
        indent=4,
        ensure_ascii=False,
    ) + "\n"
)
PY

    python3 "$MODULE/scripts/demo-icons.py" "$target"

    echo "===== Validate Complete Demo ====="

    for NAME in \
        config/privilege \
        config/resource \
        wizard/install \
        wizard/config \
        app/ui/config \
        app/gateway/defaults.json
    do

        python3 -m json.tool \
            "$target/$NAME" >/dev/null

    done

    for NAME in "$target"/cmd/*; do

        if [ -f "$NAME" ]; then
            bash -n "$NAME"
        fi

    done

    bash -n "$target/app/bin/gateway-hook"

    python3 "$ROOT/scripts/validate-elf.py" \
        "$arch" "$target/app"

    echo "===== Generate Complete Payload Inventory ====="

    (
        cd "$target/app"

        find . \
            -type f \
            ! -name 'demo-payload.sha256' \
            -print0 |
            sort -z |
            xargs -0 sha256sum \
            > gateway/demo-payload.sha256

        sha256sum -c gateway/demo-payload.sha256
    )

    # The D1 inventory covers the nine original
    # managed runtime components. The separate
    # payload inventory covers native additions too.

    echo "===== Build Demo FPK ====="

    (
        cd "$target"
        "$FNPACK" build --nosign
    )

    mapfile -t artifacts < <(
        find "$base" \
            -type f \
            -name '*.fpk'
    )

    test "${#artifacts[@]}" -eq 1

    artifact="${artifacts[0]}"

    destination="$OUTPUT/${APP}_${VERSION}_${platform}.fpk"

    install -m 644 "$artifact" "$destination.tmp"

    mv -f "$destination.tmp" "$destination"

    echo "===== Verify Packaged Manifest ====="

    tar -xOf "$destination" manifest

    mkdir -p "$base/verify"

    tar -xOf "$destination" app.tgz |
        tar -xzf - \
            --no-same-owner \
            -C "$base/verify"

    python3 "$ROOT/scripts/validate-elf.py" \
        "$arch" "$base/verify"

    (
        cd "$base/verify"
        sha256sum -c gateway/demo-payload.sha256
    )

    (
        cd "$OUTPUT"

        sha256sum "$(basename "$destination")" \
            > "$(basename "$destination").sha256"

        sha256sum -c \
            "$(basename "$destination").sha256"
    )

    echo "[OK] Demo FPK built: $arch"

    ls -lh "$destination"
}

if [ "$ARCH" = all ]; then

    build_arch amd64
    build_arch arm64

else

    build_arch "$ARCH"

fi

echo "[OK] Demo build completed"
echo "[INFO] Output: $OUTPUT"
