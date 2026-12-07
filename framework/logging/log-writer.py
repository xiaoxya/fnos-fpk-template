#!/usr/bin/env python3

import os
import sys
from pathlib import Path

os.umask(0o077)

path = Path(sys.argv[1])
limit = 5 * 1024 * 1024
count = 3

path.parent.mkdir(parents=True, exist_ok=True)

def rotate():
    oldest = Path(str(path) + f".{count}")

    if oldest.exists():
        oldest.unlink()

    for i in range(count - 1, 0, -1):
        source = Path(str(path) + f".{i}")
        target = Path(str(path) + f".{i+1}")

        if source.exists():
            source.replace(target)

    if path.exists():
        path.replace(Path(str(path) + ".1"))

f = path.open("ab", buffering=0)

try:
    for line in sys.stdin.buffer:
        if f.tell() + len(line) > limit:
            f.close()
            rotate()
            f = path.open("ab", buffering=0)

        f.write(line)
finally:
    f.close()
