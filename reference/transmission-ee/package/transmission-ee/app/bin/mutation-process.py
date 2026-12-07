#!/usr/bin/env python3

"""Controlled mutation subprocess execution.

The lifecycle lock is inherited by short-lived mutation
processes so that parent termination cannot prematurely
release the lock.

Long-lived service processes must explicitly close the
inherited descriptor before execution.

This foundation module is not yet connected to production
service controllers.
"""

import contextlib
import fcntl
import math
import os
import stat
import subprocess
import time

from pathlib import Path


LOCK_ENV = "FNOS_MUTATION_LOCK_FD"

LOCK_TIMEOUT = 120

COMMAND_TIMEOUT = 180


class MutationProcessError(RuntimeError):
    pass


class MutationLockTimeout(MutationProcessError):
    pass


def require(condition, message):

    if not condition:

        raise MutationProcessError(message)


def validate_timeout(value, maximum):

    require(
        type(value) in (int, float)
        and math.isfinite(value)
        and 0 <= value <= maximum,
        "Invalid timeout",
    )

    return value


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



def validate_root(root):

    root = Path(root)

    require(
        root.is_absolute(),
        "Application data path must be absolute",
    )

    info = root.lstat()

    require(
        stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.geteuid()
        and fnos_root_permissions(root, info),
        "Unsafe application data directory",
    )

    return root


def validate_descriptor(root, descriptor):

    root = validate_root(root)

    require(
        type(descriptor) is int
        and descriptor >= 3,
        "Invalid lifecycle lock descriptor",
    )

    path = root / "lifecycle.lock"

    expected = path.lstat()

    actual = os.fstat(descriptor)

    require(
        stat.S_ISREG(expected.st_mode)
        and stat.S_ISREG(actual.st_mode)
        and expected.st_uid == os.geteuid()
        and actual.st_uid == os.geteuid()
        and expected.st_nlink == 1
        and actual.st_nlink == 1
        and not expected.st_mode & 0o022
        and not actual.st_mode & 0o022,
        "Unsafe lifecycle lock",
    )

    require(
        (expected.st_dev, expected.st_ino)
        == (actual.st_dev, actual.st_ino),
        "Lifecycle lock descriptor identity mismatch",
    )

    return descriptor


@contextlib.contextmanager
def acquire_lock(root, timeout=LOCK_TIMEOUT):

    root = validate_root(root)

    validate_timeout(
        timeout,
        LOCK_TIMEOUT,
    )

    descriptor = os.open(
        root / "lifecycle.lock",
        os.O_RDWR
        | os.O_CREAT
        | os.O_NOFOLLOW
        | os.O_NONBLOCK
        | os.O_CLOEXEC,
        0o600,
    )

    try:

        validate_descriptor(
            root,
            descriptor,
        )

        deadline = time.monotonic() + timeout

        while True:

            try:

                fcntl.flock(
                    descriptor,
                    fcntl.LOCK_EX
                    | fcntl.LOCK_NB,
                )

                break

            except BlockingIOError:

                remaining = (
                    deadline - time.monotonic()
                )

                if remaining <= 0:

                    raise MutationLockTimeout(
                        "Application lifecycle lock busy"
                    ) from None

                time.sleep(
                    min(0.05, remaining)
                )

        yield descriptor

    finally:

        # Never call LOCK_UN here.
        #
        # flock is associated with the open file
        # description shared by inherited descriptors.
        # Explicit unlock would also release the lock
        # for a surviving mutation subprocess.

        os.close(descriptor)


def inherited_descriptor(
    root,
    environment=None,
):

    environment = (
        os.environ
        if environment is None
        else environment
    )

    value = environment.get(LOCK_ENV)

    if value is None:

        return None

    require(
        type(value) is str
        and value.isascii()
        and value.isdigit()
        and 1 <= len(value) <= 10,
        "Invalid inherited lifecycle descriptor",
    )

    descriptor = int(value)

    validate_descriptor(
        root,
        descriptor,
    )

    # Obtain a separate open file description.
    # If it can acquire the lock, the supplied descriptor
    # is not protecting an active lifecycle operation.

    probe = os.open(
        Path(root) / "lifecycle.lock",
        os.O_RDWR
        | os.O_NOFOLLOW
        | os.O_NONBLOCK
        | os.O_CLOEXEC,
    )

    try:

        validate_descriptor(
            root,
            probe,
        )

        try:

            fcntl.flock(
                probe,
                fcntl.LOCK_EX
                | fcntl.LOCK_NB,
            )

        except BlockingIOError:

            pass

        else:

            raise MutationProcessError(
                "Inherited lifecycle lock is not held"
            )

    finally:

        os.close(probe)

    # This must refer to an already locked shared open
    # description. Do not wait on a different lock.
    #
    # The independent probe alone cannot establish this.

    try:

        fcntl.flock(
            descriptor,
            fcntl.LOCK_EX
            | fcntl.LOCK_NB,
        )

    except BlockingIOError:

        raise MutationProcessError(
            "Inherited descriptor does not own lifecycle lock"
        ) from None

    return descriptor


def mutation_environment(
    root,
    descriptor,
    environment=None,
):

    validate_descriptor(
        root,
        descriptor,
    )

    result = dict(
        os.environ
        if environment is None
        else environment
    )

    # Never trust the caller's descriptor value.

    result.pop(LOCK_ENV, None)

    result.pop("LD_PRELOAD", None)

    result.pop("LD_LIBRARY_PATH", None)

    result[LOCK_ENV] = str(descriptor)

    require(
        inherited_descriptor(
            root,
            result,
        ) == descriptor,
        "Mutation lock verification failed",
    )

    return result


def service_environment(environment=None):

    result = dict(
        os.environ
        if environment is None
        else environment
    )

    result.pop(LOCK_ENV, None)
    result.pop("LD_PRELOAD", None)
    result.pop("LD_LIBRARY_PATH", None)

    return result


def normalize_command(command):

    require(
        isinstance(command, (list, tuple))
        and bool(command),
        "Invalid mutation command",
    )

    arguments = []

    for item in command:

        require(
            isinstance(item, (str, os.PathLike)),
            "Invalid command argument",
        )

        value = os.fspath(item)

        require(
            type(value) is str
            and "\x00" not in value,
            "Invalid command argument",
        )

        arguments.append(value)

    require(
        os.path.isabs(arguments[0]),
        "Mutation executable must use absolute path",
    )

    return arguments


def run_mutation(
    root,
    descriptor,
    command,
    *,
    environment=None,
    cwd=None,
    capture_output=False,
    timeout=COMMAND_TIMEOUT,
    check=False,
):

    arguments = normalize_command(command)

    validate_timeout(
        timeout,
        COMMAND_TIMEOUT,
    )

    env = mutation_environment(
        root,
        descriptor,
        environment,
    )

    return subprocess.run(
        arguments,
        env=env,
        cwd=cwd,
        close_fds=True,
        pass_fds=(descriptor,),
        capture_output=capture_output,
        text=True,
        timeout=timeout,
        check=check,
    )


def spawn_service(
    command,
    *,
    environment=None,
    cwd=None,
    stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
):

    arguments = normalize_command(command)

    # Only the designated standard streams are retained.
    # In particular, never forward the lifecycle lock.

    return subprocess.Popen(
        arguments,
        env=service_environment(environment),
        cwd=cwd,
        stdin=stdin,
        stdout=stdout,
        stderr=stderr,
        close_fds=True,
        pass_fds=(),
        start_new_session=True,
    )
