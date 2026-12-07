#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

MODULE="$ROOT/templates/fnos-fpk-gateway"

ARCH="${1:?Missing target architecture}"
PACKAGE="${2:?Missing package directory}"

case "$ARCH" in

    amd64|x86|x86_64)
        ARCH=amd64
        ;;

    arm64|arm|aarch64)
        ARCH=arm64
        ;;

    *)

        echo "[FAIL] Unsupported architecture: $ARCH"

        exit 2
        ;;

esac

command -v go >/dev/null || {

    echo "[FAIL] Go >= 1.20 is required on the build host"
    echo "Debian 13: apt-get install -y golang-go"

    exit 1
}

export GOTOOLCHAIN=local

PACKAGE="$(realpath "$PACKAGE")"

test -f "$PACKAGE/manifest"
test -f "$MODULE/go.mod"

mkdir -p \
    "$PACKAGE/app/bin" \
    "$PACKAGE/app/licenses/go"

VERSION="$(cat "$MODULE/VERSION")"

DEST="$PACKAGE/app/bin/fnos-fpk-gateway"

TEMP="$(mktemp "$PACKAGE/app/bin/.gateway-build.XXXXXX")"

trap 'rm -f -- "$TEMP"' EXIT

echo "===== Build FPK Gateway ====="

echo "Target: $ARCH"
echo "Version: $VERSION"

go version

(
    cd "$MODULE"

    go test -count=1 ./...

    CGO_ENABLED=0 \
    GOOS=linux \
    GOARCH="$ARCH" \
        go build \
            -trimpath \
            -buildvcs=false \
            -ldflags="-s -w -buildid=" \
            -o "$TEMP" \
            ./cmd/gateway
)

chmod 755 "$TEMP"

mv -f -- "$TEMP" "$DEST"

python3 "$ROOT/scripts/validate-elf.py" \
    "$ARCH" "$PACKAGE/app/bin"

GOROOT="$(go env GOROOT)"

for F in LICENSE PATENTS; do

    if [ -f "$GOROOT/$F" ]; then

        install -m 644 \
            "$GOROOT/$F" \
            "$PACKAGE/app/licenses/go/$F"

    fi

done

file "$DEST"

sha256sum "$DEST"

echo
echo "===== Synchronize Gateway Schema Modules ====="

"$ROOT/scripts/sync-gateway-schema.sh" \
    install "$PACKAGE/app"

echo "[OK] Gateway installed into $ARCH FPK workspace"
