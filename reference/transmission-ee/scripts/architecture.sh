#!/bin/bash

# Transmission EE Multi-Architecture
# RC6.1

ARCH_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

normalize_arch() {
    case "$1" in
        amd64|x86_64|x86)
            echo "amd64"
            ;;
        arm64|aarch64|arm)
            echo "arm64"
            ;;
        *)
            echo "[FAIL] Unsupported architecture: $1" >&2
            return 1
            ;;
    esac
}

HOST_ARCH="$(normalize_arch "$(dpkg --print-architecture)")" || return 1

TARGET_ARCH="$(normalize_arch "${TARGET_ARCH:-$HOST_ARCH}")" || return 1

case "$TARGET_ARCH" in

    amd64)
        PACKAGE_ARCH="x86"
        GNU_TRIPLET="x86_64-linux-gnu"
        ELF_MACHINE="Advanced Micro Devices X86-64"
        ELF_INTERPRETER="/lib64/ld-linux-x86-64.so.2"
        QEMU_ARCH="x86_64"
        ;;

    arm64)
        PACKAGE_ARCH="arm"
        GNU_TRIPLET="aarch64-linux-gnu"
        ELF_MACHINE="AArch64"
        ELF_INTERPRETER="/lib/ld-linux-aarch64.so.1"
        QEMU_ARCH="aarch64"
        ;;

esac

if [ "$HOST_ARCH" = "$TARGET_ARCH" ]; then
    BUILD_MODE="native"
else
    BUILD_MODE="qemu"
fi

CHROOT_DIR="$ARCH_ROOT/chroot/bookworm-$TARGET_ARCH"
BUILD_DIR="$ARCH_ROOT/build/$TARGET_ARCH"
RUNTIME_DIR="$ARCH_ROOT/runtime/$TARGET_ARCH"
STAGING_DIR="$ARCH_ROOT/staging/$TARGET_ARCH"
OUTPUT_DIR="$ARCH_ROOT/output/$PACKAGE_ARCH"
TOOLS_DIR="$ARCH_ROOT/tools/$HOST_ARCH"
LOCK_DIR="$ARCH_ROOT/locks/$TARGET_ARCH"
PACKAGE_DIR="$ARCH_ROOT/package-work/$TARGET_ARCH/transmission-ee"

export HOST_ARCH TARGET_ARCH PACKAGE_ARCH
export GNU_TRIPLET ELF_MACHINE ELF_INTERPRETER
export QEMU_ARCH BUILD_MODE
export CHROOT_DIR BUILD_DIR RUNTIME_DIR
export STAGING_DIR OUTPUT_DIR TOOLS_DIR
export LOCK_DIR PACKAGE_DIR

architecture_info() {
    printf '%-22s %s\n' \
        "Host architecture:" "$HOST_ARCH" \
        "Target architecture:" "$TARGET_ARCH" \
        "Package architecture:" "$PACKAGE_ARCH" \
        "Build mode:" "$BUILD_MODE" \
        "GNU triplet:" "$GNU_TRIPLET" \
        "ELF machine:" "$ELF_MACHINE" \
        "Chroot:" "$CHROOT_DIR" \
        "Build directory:" "$BUILD_DIR" \
        "Runtime directory:" "$RUNTIME_DIR" \
        "Staging directory:" "$STAGING_DIR" \
        "Package directory:" "$PACKAGE_DIR" \
        "Output directory:" "$OUTPUT_DIR" \
        "Tools directory:" "$TOOLS_DIR" \
        "Lock directory:" "$LOCK_DIR"
}
