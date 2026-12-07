#!/usr/bin/env python3

"""Locked restoration of Transmission settings backups."""

import json
import os
import re
import runpy
import stat
import subprocess
import sys
import tempfile

from pathlib import Path


BASE = Path(__file__).resolve().parent
LOCK_ENV = "FNOS_MUTATION_LOCK_FD"

MUTATION = runpy.run_path(
    str(BASE / "mutation-process.py")
)

RECOVERY = runpy.run_path(
    str(BASE / "transaction-recovery.py")
)

JOURNAL = RECOVERY["JOURNAL"]

MAX_SETTINGS = JOURNAL["MAX_SNAPSHOT"]


class RestoreError(RuntimeError):
    pass


def require(condition, message):

    if not condition:
        raise RestoreError(message)


def fnos_root_permissions(path, info):
    """Allow group write only for the native package data root.

    Private files and transaction subdirectories retain their
    original permission requirements.
    """
    import grp
    import pwd
    import re

    path = Path(path)
    uid = os.geteuid()

    if not stat.S_ISDIR(info.st_mode):
        return False

    if info.st_uid != uid:
        return False

    mode = stat.S_IMODE(info.st_mode)

    # Preserve the existing strict policy.
    if not mode & 0o022:
        return True

    # Never grant a group-write exception to root.
    if uid == 0:
        return False

    # Only the native fnOS data-root layout is eligible.
    if not re.fullmatch(
        r"/vol[0-9]+/@appdata/transmission-ee",
        str(path),
    ):
        return False

    # Refuse world-write and unexpected permission modes.
    if mode != 0o770:
        return False

    try:
        account = pwd.getpwuid(uid)
        group = grp.getgrgid(info.st_gid)

        if account.pw_name != "transmission-ee":
            return False

        if group.gr_name != "transmission-ee":
            return False

        # The package group must actually belong to
        # the executing package account.
        if info.st_gid not in {
            os.getegid(),
            *os.getgroups(),
        }:
            return False

        # Refuse additional named group members.
        if set(group.gr_mem) - {account.pw_name}:
            return False

        # Also check primary-group membership.
        if any(
            user.pw_gid == info.st_gid
            and user.pw_uid != uid
            for user in pwd.getpwall()
        ):
            return False

    except (KeyError, OSError):
        return False

    return True



def private_directory(path):

    info = path.lstat()

    require(
        stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.geteuid()
        and fnos_root_permissions(path, info),
        "Unsafe configuration directory",
    )

    return path


def read_settings(path):

    data = JOURNAL["read_private_file"](
        path,
        MAX_SETTINGS,
    )

    document = JOURNAL["strict_json"](data)

    require(
        isinstance(document, dict),
        "Invalid settings document",
    )

    return data


def clean_environment(environment):

    result = dict(environment)

    for name in (
        LOCK_ENV,
        "LD_LIBRARY_PATH",
        "LD_PRELOAD",
        "BASH_ENV",
        "ENV",
        "PYTHONPATH",
        "PYTHONHOME",
    ):

        result.pop(name, None)

    result["PATH"] = (
        "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    )

    return result


def ensure_clean_recovery(root):

    plan = RECOVERY["recovery_plan"](root)

    require(
        plan["status"] == "clean",
        "Pending transaction requires recovery review",
    )


def ensure_stopped(root, environment):

    status = subprocess.run(
        [
            "/bin/bash",
            str(BASE / "service-control"),
            "core-status",
        ],
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=30,
        close_fds=True,
    )

    require(
        status.returncode == 3,
        "Transmission must be stopped before restore",
    )

    # PID remnants may represent an incomplete launch
    # handoff. Do not interpret an unhealthy service
    # as proof that restoration is safe.

    for filename in (
        "app.pid",
        "gateway.pid",
    ):

        path = root / filename

        require(
            not path.exists()
            and not path.is_symlink(),
            "Service PID record requires safe cleanup",
        )

    socket = (
        BASE.parent
        / "transmission-gateway.sock"
    )

    require(
        not socket.exists()
        and not socket.is_symlink(),
        "Gateway socket requires safe cleanup",
    )


def restore(name, environment=None):

    environment = (
        dict(os.environ)
        if environment is None
        else dict(environment)
    )

    require(
        isinstance(name, str)
        and re.fullmatch(
            r"settings-[0-9-]+\.json",
            name,
        ),
        "Invalid backup filename",
    )

    # Restore is a public maintenance operation.
    # It must obtain a fresh independent lock.

    require(
        LOCK_ENV not in environment,
        "Unexpected inherited lifecycle lock",
    )

    app = Path(
        environment["TRIM_APPDEST"]
    ).resolve(strict=True)

    root = Path(
        environment["TRIM_PKGVAR"]
    ).resolve(strict=True)

    require(
        app / "bin" == BASE,
        "Application directory mismatch",
    )

    environment = clean_environment(environment)

    with MUTATION["acquire_lock"](
        root
    ) as descriptor:

        ensure_clean_recovery(root)

        config = private_directory(
            root / "config"
        )

        backups = private_directory(
            root / "backups"
        )

        settings = config / "settings.json"

        # Read the selected backup before rotation.
        # Keep its validated bytes in memory.

        data = read_settings(
            backups / name
        )

        ensure_stopped(
            root,
            environment,
        )

        original = read_settings(settings)

        child_environment = MUTATION[
            "mutation_environment"
        ](
            root,
            descriptor,
            environment,
        )

        # Preserve the existing backup implementation.
        # The child retains the lock if this parent dies.

        result = subprocess.run(
            [
                sys.executable,
                "-I",
                str(BASE / "manage-config.py"),
                "backup",
            ],
            env=child_environment,
            pass_fds=(descriptor,),
            close_fds=True,
            stdin=subprocess.DEVNULL,
            timeout=120,
        )

        require(
            result.returncode == 0,
            "Current configuration backup failed",
        )

        require(
            read_settings(settings) == original,
            "Live configuration changed during backup",
        )

        ensure_clean_recovery(root)
        ensure_stopped(root, environment)

        fd, filename = tempfile.mkstemp(
            prefix=".restore.",
            dir=config,
        )

        temporary = Path(filename)

        try:

            with os.fdopen(fd, "wb") as output:

                os.fchmod(
                    output.fileno(),
                    0o600,
                )

                output.write(data)
                output.flush()
                os.fsync(output.fileno())

            os.replace(
                temporary,
                settings,
            )

            JOURNAL["fsync_directory"](
                config
            )

            require(
                read_settings(settings) == data,
                "Restored configuration verification failed",
            )

        finally:

            temporary.unlink(
                missing_ok=True
            )

    print("[OK] 配置已恢复")
    print("请通过飞牛应用中心重新启动应用")

    return 0


def main():

    os.umask(0o077)

    try:

        require(
            len(sys.argv) == 2,
            "Invalid restore arguments",
        )

        return restore(sys.argv[1])

    except RestoreError as exc:

        print(
            "[FAIL]",
            str(exc),
            file=sys.stderr,
        )

        return 1

    except Exception as exc:

        print(
            "[FAIL] 配置恢复失败:",
            type(exc).__name__,
            file=sys.stderr,
        )

        return 1


if __name__ == "__main__":
    sys.exit(main())
