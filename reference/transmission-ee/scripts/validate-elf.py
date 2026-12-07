#!/usr/bin/env python3

import sys
from pathlib import Path

MACHINES = {
    "amd64": 62,
    "arm64": 183
}

if len(sys.argv) != 3:
    sys.exit("Usage: validate-elf.py ARCH DIRECTORY")

arch = sys.argv[1]
root = Path(sys.argv[2])

if arch not in MACHINES:
    sys.exit("[FAIL] Unsupported architecture")

if not root.is_dir():
    sys.exit("[FAIL] Directory does not exist")

checked = 0
errors = 0

for path in sorted(root.rglob("*")):
    if path.is_symlink() or not path.is_file():
        continue

    with path.open("rb") as f:
        header = f.read(20)

    if header[:4] != b"\x7fELF":
        continue

    checked += 1

    valid = (
        len(header) >= 20
        and header[4] == 2
        and header[5] == 1
        and int.from_bytes(
            header[18:20], "little"
        ) == MACHINES[arch]
    )

    if valid:
        print("[OK]", arch, path.relative_to(root))
    else:
        errors += 1
        print("[FAIL]", path)

print()
print("ELF files checked:", checked)
print("Errors:", errors)

if checked == 0 or errors:
    sys.exit(1)

print("[OK] ELF architecture validation passed")
