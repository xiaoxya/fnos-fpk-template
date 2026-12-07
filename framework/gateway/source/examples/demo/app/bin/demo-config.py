#!/usr/bin/env python3

import argparse
import copy
import json
import os
import runpy
import stat
import subprocess
import sys
import tempfile

from pathlib import Path


os.umask(0o077)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def atomic_write(path, data):

    fd, temporary = tempfile.mkstemp(
        prefix=".gateway-config-",
        dir=path.parent,
    )

    try:

        with os.fdopen(
            fd, "w", encoding="utf-8"
        ) as f:

            json.dump(
                data,
                f,
                ensure_ascii=False,
                indent=4,
            )

            f.write("\n")
            f.flush()
            os.fsync(f.fileno())

        os.chmod(temporary, 0o600)

        os.replace(temporary, path)

        dfd = os.open(
            path.parent,
            os.O_RDONLY | os.O_DIRECTORY,
        )

        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)

    finally:

        if os.path.exists(temporary):
            os.unlink(temporary)


def build_target(old, choice):

    require(
        choice in ("keep", "enabled", "disabled"),
        "Invalid diagnostic logging setting",
    )

    result = copy.deepcopy(old)

    if choice != "keep":

        result["logging"]["debug"] = (
            choice == "enabled"
        )

    return result


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "command",
        choices=["validate", "apply"],
    )

    args = parser.parse_args()

    require(
        os.geteuid() != 0,
        "Demo configuration must not run as root",
    )

    app = Path(
        os.environ["TRIM_APPDEST"]
    ).resolve(strict=True)

    var = Path(
        os.environ["TRIM_PKGVAR"]
    ).resolve(strict=True)

    require(
        app != var,
        "Invalid application directories",
    )

    schema = runpy.run_path(
        str(app / "bin/config-schema.py")
    )

    directory = var / "config"

    require(
        not directory.is_symlink(),
        "Unsafe configuration directory",
    )

    path = directory / "gateway.json"

    require(
        not path.is_symlink()
        and path.is_file(),
        "Gateway configuration missing or unsafe",
    )

    info = path.stat()

    require(
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and info.st_uid == os.geteuid(),
        "Unsafe configuration ownership",
    )

    old = schema["load_config"](path)

    schema["validate_config"](old)

    require(
        old["application"]["appname"]
            == "fnos-gateway-demo"
        and old["upstream"]["adapter"] == "generic"
        and old["gateway"]["enabled"] is False,
        "Unexpected demo configuration identity",
    )

    choice = os.environ.get(
        "wizard_gateway_debug", "keep"
    )

    new = build_target(old, choice)

    schema["validate_config"](new)

    if args.command == "validate":

        print("[OK] Demo configuration validated")
        return

    if old == new:

        print("[OK] Configuration unchanged")
        return

    hook = str(app / "bin/gateway-hook")

    def call(command, check=True):

        return subprocess.run(
            [hook, command],
            check=check,
            timeout=60,
        )

    status = call("status", check=False)

    require(
        status.returncode in (0, 3),
        "Gateway must be healthy or stopped",
    )

    running = status.returncode == 0

    if running:
        call("stop")

    try:

        atomic_write(path, new)

        if running:
            call("start")
            call("health")

    except Exception:

        print(
            "[WARN] Restoring previous configuration",
            file=sys.stderr,
        )

        if running:
            call("stop")

        atomic_write(path, old)

        if running:
            call("start")
            call("health")

        raise

    print("[OK] Demo configuration applied")


if __name__ == "__main__":

    try:
        main()

    except (
        OSError,
        ValueError,
        KeyError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as exc:

        print("[FAIL]", str(exc), file=sys.stderr)
        sys.exit(1)
