#!/usr/bin/env python3

import os
import stat
import sys
from pathlib import Path

LIMIT = 256 * 1024

os.umask(0o077)


def open_log(path, truncate=False):

    flags = (
        os.O_WRONLY |
        os.O_CREAT |
        os.O_NOFOLLOW |
        os.O_NONBLOCK
    )

    if not truncate:
        flags |= os.O_APPEND

    fd = os.open(path, flags, 0o600)

    try:

        info = os.fstat(fd)

        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Invalid diagnostic file")

        if info.st_nlink != 1:
            raise ValueError("Unsafe diagnostic file")

        os.fchmod(fd, 0o600)

        if truncate:
            os.ftruncate(fd, 0)

        return fd

    except Exception:

        os.close(fd)
        raise


def append_message(path, message):

    fd = open_log(path)

    try:

        data = (message + "\n").encode(
            "utf-8", errors="replace"
        )[:8192]

        if os.fstat(fd).st_size + len(data) > LIMIT:
            os.ftruncate(fd, 0)

        os.write(fd, data)

    finally:

        os.close(fd)


def drain_stream(path):

    fd = None

    try:

        fd = open_log(path, truncate=True)

    except Exception:

        print(
            "[WARN] Unable to open diagnostic log",
            file=sys.stderr,
        )

    total = 0

    try:

        while True:

            chunk = sys.stdin.buffer.read1(8192)

            if not chunk:
                break

            if fd is None or total >= LIMIT:
                continue

            data = chunk[:LIMIT-total]

            try:

                written = os.write(fd, data)
                total += written

            except OSError:

                os.close(fd)
                fd = None

    finally:

        if fd is not None:
            os.close(fd)


def main():

    if len(sys.argv) < 3:
        raise ValueError("Invalid arguments")

    mode = sys.argv[1]
    path = Path(sys.argv[2])

    if not path.is_absolute():
        raise ValueError("Absolute path required")

    if mode == "append" and len(sys.argv) == 4:

        append_message(path, sys.argv[3])

    elif mode == "stream" and len(sys.argv) == 3:

        drain_stream(path)

    else:

        raise ValueError("Invalid diagnostic operation")


if __name__ == "__main__":

    try:

        main()

    except Exception as exc:

        print(
            "[WARN] Diagnostic writer:",
            type(exc).__name__,
            file=sys.stderr,
        )

        sys.exit(1)
