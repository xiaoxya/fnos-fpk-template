#!/usr/bin/env python3

import os
import sys
from pathlib import Path

os.umask(0o077)

root = Path(os.environ["TRIM_PKGVAR"])
directory = root / "backups"



def rotate():

    directory.mkdir(parents=True, exist_ok=True)
    directory.chmod(0o700)

    policies = {
        "settings-*.json": 10,
        "pre-upgrade-*.tar.gz": 5
    }

    for pattern, keep in policies.items():
        files = sorted(
            [
                f for f in directory.glob(pattern)
                if f.is_file() and not f.is_symlink()
            ],
            key=lambda f: f.stat().st_mtime_ns,
            reverse=True
        )

        for file in files[keep:]:
            file.unlink()
            print("[CLEAN]", file.name)

        print(
            "[OK]",
            pattern,
            "保留",
            min(len(files), keep),
            "份"
        )


def main():

    import runpy

    try:

        locking = runpy.run_path(
            str(
                Path(__file__).resolve().parent
                / "config-writer-lock.py"
            )
        )

        with locking["writer_lock"](
            root,
            "rotate",
        ):

            rotate()

    except Exception as exc:

        print(
            "[FAIL] Backup rotation failed:",
            type(exc).__name__,
            file=sys.stderr,
        )

        return 1

    return 0


sys.exit(main())
