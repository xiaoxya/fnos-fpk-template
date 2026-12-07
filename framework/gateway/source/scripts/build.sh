#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

cd "$ROOT"

ARCH="${1:-all}"

build_arch() {

    local target="$1"

    case "$target" in
        amd64|arm64) ;;
        *)
            echo "[FAIL] Unsupported architecture"
            exit 1
            ;;
    esac

    mkdir -p "dist/$target"

    echo "===== Build Gateway: $target ====="

    CGO_ENABLED=0 \
    GOOS=linux \
    GOARCH="$target" \
    go build \
        -trimpath \
        -ldflags="-s -w -buildid=" \
        -o "dist/$target/fnos-fpk-gateway" \
        ./cmd/gateway

    file "dist/$target/fnos-fpk-gateway"

    (
        cd "dist/$target"

        sha256sum fnos-fpk-gateway \
            > fnos-fpk-gateway.sha256

        sha256sum -c fnos-fpk-gateway.sha256
    )

    echo "[OK] Gateway build completed: $target"
}

echo "===== Go Version ====="

go version

echo "===== Go Tests ====="

go test -v ./...

case "$ARCH" in

    amd64|arm64)
        build_arch "$ARCH"
        ;;

    all)
        build_arch amd64
        build_arch arm64
        ;;

    *)
        echo "Usage: $0 [amd64|arm64|all]"
        exit 1
        ;;

esac

echo
echo "===== Build Outputs ====="

find dist -type f -printf '%P\n'

echo "[OK] Multi-architecture gateway build completed"
