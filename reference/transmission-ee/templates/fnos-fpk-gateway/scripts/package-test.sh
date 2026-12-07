#!/bin/bash
set -euo pipefail

MODULE="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(cd "$MODULE/../.." && pwd)"

FNPACK="$ROOT/tools/fnpack"

APP="fnos-gateway-test"
VERSION="0.1.0-1"
PREFIX="/app/fnos-gateway-test"

ARCH="${1:-all}"

WORK="$(mktemp -d "$MODULE/.fpk-test.XXXXXXXX")"
OUTPUT="$MODULE/dist/fpk"

mkdir -p "$OUTPUT"

cleanup() {
    rm -rf -- "$WORK"
}

trap cleanup EXIT

echo "=========================================="
echo " fnOS Gateway Test FPK Builder"
echo "=========================================="

test -x "$FNPACK"

echo "===== Verify fnpack ====="

(
    cd "$ROOT/tools"
    sha256sum -c ../locks/fnpack.sha256
)

build_arch() {

    local target="$1"
    local platform
    local binary
    local package
    local artifact
    local destination

    case "$target" in
        amd64)
            platform=x86
            ;;
        arm64)
            platform=arm
            ;;
        *)
            echo "[FAIL] Unsupported architecture"
            return 1
            ;;
    esac

    binary="$MODULE/dist/$target/fnos-fpk-gateway"

    test -x "$binary"

    (
        cd "$(dirname "$binary")"
        sha256sum -c fnos-fpk-gateway.sha256
    )

    echo
    echo "===== Create FPK: $target ====="

    mkdir -p "$WORK/$target"

    (
        cd "$WORK/$target"
        "$FNPACK" create "$APP"
    )

    package="$WORK/$target/$APP"

    test -d "$package"

    mkdir -p \
        "$package/app/bin" \
        "$package/app/ui/images" \
        "$package/config" \
        "$package/cmd"

    install -m 755 \
        "$binary" \
        "$package/app/bin/fnos-fpk-gateway"

    echo "===== Create Manifest ====="

    cat > "$package/manifest" <<EOF
appname = $APP
version = $VERSION
display_name = FPK Gateway Test
desc = fnOS unified gateway and mobile WebView integration test.
platform = $platform
source = thirdparty
maintainer = Miaoist
distributor = Miaoist
os_min_version = 1.1.3100
desktop_uidir = ui
desktop_applaunchname = $APP.Application
ctl_stop = true
EOF

    echo "===== Configure Application Entry ====="

    cat > "$package/app/ui/config" <<EOF
{
    ".url": {
        "$APP.Application": {
            "title": "FPK Gateway Test",
            "icon": "images/icon_{0}.png",
            "type": "url",
            "protocol": "",
            "gatewayPrefix": "$PREFIX",
            "gatewaySocket": "app.sock",
            "url": "$PREFIX/",
            "allUsers": false,
            "control": {
                "accessPerm": "readonly"
            }
        }
    }
}
EOF

    echo "===== Configure Privilege ====="

    cat > "$package/config/privilege" <<EOF
{
    "defaults": {
        "run-as": "package"
    },
    "username": "$APP",
    "groupname": "$APP"
}
EOF

    echo '{}' > "$package/config/resource"

    echo "===== Generate Application Icons ====="

    python3 - "$package" <<'PY'
import sys
import struct
import zlib
from pathlib import Path

root = Path(sys.argv[1])

def chunk(kind, data):
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(
            ">I",
            zlib.crc32(kind + data) & 0xffffffff
        )
    )

def segment_distance(x, y, ax, ay, bx, by):
    dx = bx - ax
    dy = by - ay
    t = (
        (x - ax) * dx + (y - ay) * dy
    ) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))

    return (
        (x - ax - t * dx) ** 2
        + (y - ay - t * dy) ** 2
    ) ** 0.5

def create_icon(size, dest):
    data = bytearray()

    for y in range(size):
        data.append(0)

        for x in range(size):
            u = (x + 0.5) / size
            v = (y + 0.5) / size

            radius = 0.18

            cx = min(max(u, radius), 1-radius)
            cy = min(max(v, radius), 1-radius)

            if (u-cx)**2 + (v-cy)**2 > radius**2:
                rgba = (0, 0, 0, 0)

            else:
                rgba = (
                    20 + int(v * 8),
                    125 + int(v * 30),
                    105 + int(v * 22),
                    255
                )

                circle = (
                    (u-0.5)**2 + (v-0.5)**2
                ) ** 0.5

                if abs(circle-0.30) < 0.018:
                    rgba = (220, 255, 240, 255)

                d1 = segment_distance(
                    u, v, 0.31, 0.50, 0.45, 0.64
                )

                d2 = segment_distance(
                    u, v, 0.45, 0.64, 0.70, 0.36
                )

                if min(d1, d2) < 0.035:
                    rgba = (255, 255, 255, 255)

            data.extend(rgba)

    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(
            b"IHDR",
            struct.pack(
                ">IIBBBBB",
                size, size, 8, 6, 0, 0, 0
            )
        )
        + chunk(b"IDAT", zlib.compress(data, 9))
        + chunk(b"IEND", b"")
    )

    dest.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    dest.write_bytes(png)

    print("[OK]", dest.name, size, "x", size)

for size, name in [
    (64, "ICON.PNG"),
    (256, "ICON_256.PNG"),
    (64, "app/ui/images/icon_64.png"),
    (256, "app/ui/images/icon_256.png")
]:
    create_icon(size, root / name)
PY

    echo "===== Create Gateway Lifecycle ====="

    cat > "$package/cmd/main" <<'LIFECYCLE_EOF'
#!/bin/bash
set -u

APP="${TRIM_APPDEST:?TRIM_APPDEST missing}"
DATA="${TRIM_PKGVAR:?TRIM_PKGVAR missing}"

BIN="$APP/bin/fnos-fpk-gateway"
SOCKET="$APP/app.sock"

PREFIX="/app/fnos-gateway-test"

PIDFILE="$DATA/gateway.pid"
LOGFILE="$DATA/gateway.log"
LOCKFILE="$DATA/gateway.lock"

umask 077

mkdir -p "$DATA" || exit 1

write_error() {

    echo "[ERROR] $*" >&2

    if [ -n "${TRIM_TEMP_LOGFILE:-}" ]; then
        printf '%s\n' "$*" \
            > "$TRIM_TEMP_LOGFILE" 2>/dev/null || true
    fi
}

process_running() {

    local pid
    local actual
    local expected

    [ -f "$PIDFILE" ] || return 1

    read -r pid < "$PIDFILE" || return 1

    [[ "$pid" =~ ^[1-9][0-9]*$ ]] || return 1

    kill -0 "$pid" 2>/dev/null || return 1

    actual="$(readlink -f "/proc/$pid/exe" 2>/dev/null)" ||
        return 1

    expected="$(readlink -f "$BIN" 2>/dev/null)" ||
        return 1

    [ "$actual" = "$expected" ]
}

socket_healthy() {

    [ -S "$SOCKET" ] || return 1

    curl \
        --unix-socket "$SOCKET" \
        --max-time 2 \
        -fsS \
        "http://localhost$PREFIX/health" \
        >/dev/null 2>&1
}

service_running() {
    process_running && socket_healthy
}

remove_stale_socket() {

    if [ ! -e "$SOCKET" ] && [ ! -L "$SOCKET" ]; then
        return 0
    fi

    if [ -L "$SOCKET" ] || [ ! -S "$SOCKET" ]; then
        write_error "Unexpected file at socket path"
        return 1
    fi

    # Only remove sockets when ss confirms no listener.
    local listeners
    local resolved

    command -v ss >/dev/null 2>&1 || return 1

    resolved="$(readlink -f "$SOCKET")" || return 1

    listeners="$(ss -H -xl)" || return 1

    if grep -Fq -- "$resolved" <<< "$listeners" ||
       grep -Fq -- "$SOCKET" <<< "$listeners"; then
        write_error "Gateway socket still has a listener"
        return 1
    fi

    rm -f -- "$SOCKET"
}

stop_gateway() {

    local pid

    if process_running; then

        read -r pid < "$PIDFILE"

        kill -TERM "$pid" 2>/dev/null || true

        for i in $(seq 1 50); do

            if ! process_running; then
                break
            fi

            sleep 0.2

        done

        if process_running; then
            write_error "Gateway shutdown timed out"
            return 1
        fi

    fi

    remove_stale_socket || return 1

    rm -f -- "$PIDFILE"

    echo "[OK] Gateway stopped"

    return 0
}

start_gateway() {

    local pid
    local owner_group

    if service_running; then
        echo "[OK] Gateway already running"
        return 0
    fi

    if process_running; then
        write_error "Gateway process exists but health check failed"
        return 1
    fi

    if [ "$(id -u)" -eq 0 ]; then
        write_error "Refusing to run gateway as root"
        return 1
    fi

    [ -x "$BIN" ] || {
        write_error "Gateway binary not found"
        return 1
    }

    command -v curl >/dev/null 2>&1 || {
        write_error "curl is required"
        return 1
    }

    remove_stale_socket || return 1

    rm -f -- "$PIDFILE"

    printf '\n[%s] Starting gateway\n' \
        "$(date '+%F %T')" >> "$LOGFILE"

    nohup "$BIN" \
        --socket "$SOCKET" \
        --prefix "$PREFIX" \
        --title "FPK Gateway Test" \
        </dev/null >>"$LOGFILE" 2>&1 &

    pid="$!"

    printf '%s\n' "$pid" > "$PIDFILE"

    for i in $(seq 1 40); do

        if service_running; then

            owner_group="$(stat -c '%G' "$APP")"

            if ! chgrp "$owner_group" "$SOCKET"; then
                stop_gateway
                write_error "Unable to set socket group"
                return 1
            fi

            if ! chmod 660 "$SOCKET"; then
                stop_gateway
                return 1
            fi

            echo "[OK] Gateway started: PID=$pid"
            return 0
        fi

        if ! kill -0 "$pid" 2>/dev/null; then
            break
        fi

        sleep 0.25

    done

    if process_running; then
        stop_gateway || return 1
    fi

    rm -f -- "$PIDFILE"

    write_error "Gateway failed to start"

    tail -n 20 "$LOGFILE" >&2 || true

    return 1
}

case "${1:-status}" in

    status)
        if service_running; then
            exit 0
        fi

        exit 3
        ;;

    start|stop)
        exec flock \
            --exclusive \
            --timeout 30 \
            --close \
            "$LOCKFILE" \
            "$0" "_locked_${1}"
        ;;

    _locked_start)
        start_gateway
        ;;

    _locked_stop)
        stop_gateway
        ;;

    *)
        echo "Usage: $0 {start|stop|status}" >&2
        exit 2
        ;;

esac
LIFECYCLE_EOF

    chmod 755 "$package/cmd/main"

    echo "===== Initialize Lifecycle Callbacks ====="

    for callback in \
        install_init \
        install_callback \
        config_init \
        config_callback \
        upgrade_init \
        upgrade_callback \
        uninstall_init \
        uninstall_callback
    do
        cat > "$package/cmd/$callback" <<'EOF'
#!/bin/bash
exit 0
EOF

        chmod 755 "$package/cmd/$callback"
    done

    echo "===== Validate Package ====="

    for json in \
        app/ui/config \
        config/privilege \
        config/resource
    do
        python3 -m json.tool \
            "$package/$json" >/dev/null

        echo "[OK] JSON: $json"
    done

    for script in "$package"/cmd/*; do
        bash -n "$script"
    done

    echo "[OK] Bash syntax"

    python3 "$ROOT/scripts/validate-elf.py" \
        "$target" \
        "$package/app"

    echo "===== Build FPK ====="

    (
        cd "$package"
        "$FNPACK" build --nosign
    )

    artifact="$(find "$WORK/$target" \
        -type f -name '*.fpk' -print -quit)"

    test -n "$artifact"
    test -s "$artifact"

    destination="$OUTPUT/${APP}_${VERSION}_${platform}.fpk"

    install -m 644 "$artifact" "$destination"

    (
        cd "$OUTPUT"

        sha256sum "$(basename "$destination")" \
            > "$(basename "$destination").sha256"

        sha256sum -c \
            "$(basename "$destination").sha256"
    )

    echo "===== Verify FPK Manifest ====="

    tar -xOf "$destination" manifest

    echo "===== Verify FPK Payload ====="

    mkdir -p "$WORK/verify-$target"

    tar -xOf "$destination" app.tgz |
        tar -xzf - \
            --no-same-owner \
            -C "$WORK/verify-$target"

    python3 "$ROOT/scripts/validate-elf.py" \
        "$target" \
        "$WORK/verify-$target"

    echo "[OK] FPK build completed: $target"

    ls -lh "$destination"
}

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
        exit 2
        ;;

esac

echo
echo "=========================================="
echo " Gateway Test FPK Build Completed"
echo "=========================================="

ls -lh "$OUTPUT"

echo "Output: $OUTPUT"
