#!/usr/bin/env python3

"""Durable PID publication before service exec.

This internal launcher requires an inherited lifecycle
lock. It publishes its own PID before replacing itself
with a long-running service.

The lifecycle descriptor remains open until execve()
succeeds and FD_CLOEXEC closes it.

The production service controllers do not use this
launcher yet.
"""

import argparse
import os
import runpy
import stat
import sys
import tempfile

from pathlib import Path


BASE = Path(__file__).resolve().parent

MUTATION = runpy.run_path(
    str(BASE / "mutation-process.py")
)

JOURNAL = runpy.run_path(
    str(BASE / "transaction-journal.py")
)

ALLOWED_PID_FILES = {
    "app.pid",
    "gateway.pid",
}


class ServiceLaunchError(RuntimeError):
    pass


def require(condition, message):

    if not condition:

        raise ServiceLaunchError(message)


def validate_pid_target(root, filename):

    root = MUTATION["validate_root"](root)

    require(
        type(filename) is str
        and filename in ALLOWED_PID_FILES,
        "Unsupported service PID filename",
    )

    target = root / filename

    require(
        not target.exists()
        and not target.is_symlink(),
        "Service PID record already exists",
    )

    return target


def publish_pid(root, filename):

    target = validate_pid_target(
        root,
        filename,
    )

    descriptor, name = tempfile.mkstemp(
        prefix=".service-pid-",
        suffix=".tmp",
        dir=target.parent,
    )

    temporary = Path(name)

    try:

        with os.fdopen(
            descriptor,
            "wb",
        ) as stream:

            os.fchmod(
                stream.fileno(),
                0o600,
            )

            stream.write(
                f"{os.getpid()}\n".encode("ascii")
            )

            stream.flush()

            os.fsync(
                stream.fileno()
            )

        # Publish without overwriting an existing
        # PID record, even if the target appeared
        # after initial validation.

        os.link(
            temporary,
            target,
            follow_symlinks=False,
        )

        temporary.unlink()

        JOURNAL["fsync_directory"](
            target.parent
        )

        info = target.lstat()

        require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.geteuid()
            and info.st_nlink == 1
            and info.st_mode & 0o777 == 0o600,
            "Unsafe published service PID",
        )

        return target

    finally:

        temporary.unlink(
            missing_ok=True
        )


def validate_executable(command):

    arguments = MUTATION[
        "normalize_command"
    ](command)

    executable = Path(arguments[0])

    info = executable.stat()

    require(
        stat.S_ISREG(info.st_mode)
        and os.access(executable, os.X_OK),
        "Service executable unavailable",
    )

    require(
        not info.st_mode & (
            stat.S_ISUID | stat.S_ISGID
        ),
        "Privileged service executable rejected",
    )

    return arguments


def launch(
    root,
    filename,
    command,
    environment=None,
):

    root = MUTATION["validate_root"](
        root
    )

    descriptor = MUTATION[
        "inherited_descriptor"
    ](
        root,
        environment,
    )

    require(
        descriptor is not None,
        "Inherited lifecycle lock required",
    )

    require(
        os.getsid(0) == os.getpid(),
        "Independent service session required",
    )

    arguments = validate_executable(
        command
    )

    # Validate the target before publishing anything.

    validate_pid_target(
        root,
        filename,
    )

    clean_environment = MUTATION[
        "service_environment"
    ](environment)

    # Set close-on-exec, not close-now.
    #
    # If execve fails, the process still holds the
    # lifecycle descriptor until process exit.

    os.set_inheritable(
        descriptor,
        False,
    )

    target = publish_pid(
        root,
        filename,
    )

    require(
        target.read_text() == f"{os.getpid()}\n",
        "Published service PID mismatch",
    )

    # No fork occurs here. The service receives the
    # same PID as the startup helper.
    #
    # If execve fails, retain the PID record for
    # subsequent controlled stale-record inspection.

    os.execve(
        arguments[0],
        arguments,
        clean_environment,
    )


def main():

    parser = argparse.ArgumentParser(
        description="Controlled internal service launcher"
    )

    parser.add_argument(
        "--root",
        required=True,
    )

    parser.add_argument(
        "--pid-file",
        required=True,
        choices=sorted(ALLOWED_PID_FILES),
    )

    parser.add_argument(
        "command",
        nargs=argparse.REMAINDER,
    )

    options = parser.parse_args()

    command = options.command

    if command and command[0] == "--":

        command = command[1:]

    launch(
        options.root,
        options.pid_file,
        command,
    )

    return 0


if __name__ == "__main__":

    try:

        sys.exit(main())

    except Exception as exc:

        # Avoid printing service arguments, environment
        # data or any authentication material.

        print(
            "[FAIL] Controlled service launch: "
            + type(exc).__name__,
            file=sys.stderr,
        )

        sys.exit(1)
