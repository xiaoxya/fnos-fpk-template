#!/usr/bin/env python3

"""Persist an authorized Core patch without rebuilding its target.

The caller must:
  - Hold lifecycle.lock.
  - Authorize the complete frozen transaction.
  - Stop Transmission before writing.
  - Snapshot settings.json for rollback.

This module does not control services or issue authorization.
"""

import json
import os
import runpy
import socket
import stat
import tempfile

from pathlib import Path


BASE = Path(__file__).resolve().parent

PATCH = runpy.run_path(
    str(BASE / "core-patch.py")
)

MAX_SETTINGS_SIZE = 8 * 1024 * 1024


class FrozenWriterError(ValueError):
    """Safe frozen configuration write failure."""


def reject_duplicate_keys(items):

    result = {}

    for key, value in items:

        if key in result:

            raise FrozenWriterError(
                "Duplicate settings field"
            )

        result[key] = value

    return result


def reject_constant(value):

    raise FrozenWriterError(
        "Invalid JSON constant"
    )


def load_settings(path):

    path = Path(path)

    fd = os.open(
        path,
        os.O_RDONLY
        | os.O_NOFOLLOW
        | os.O_NONBLOCK
        | os.O_CLOEXEC,
    )

    with os.fdopen(fd, "rb") as source:

        info = os.fstat(source.fileno())

        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_uid != os.geteuid()
        ):

            raise FrozenWriterError(
                "Unsafe settings file"
            )

        data = source.read(
            MAX_SETTINGS_SIZE + 1
        )

    if len(data) > MAX_SETTINGS_SIZE:

        raise FrozenWriterError(
            "Settings file exceeds size limit"
        )

    try:

        settings = json.loads(
            data,
            object_pairs_hook=reject_duplicate_keys,
            parse_constant=reject_constant,
        )

    except (ValueError, UnicodeError):

        raise FrozenWriterError(
            "Invalid settings JSON"
        ) from None

    if not isinstance(settings, dict):

        raise FrozenWriterError(
            "Invalid settings structure"
        )

    return settings


def port_available(port, udp=False):

    """Check whether a stopped Core can bind its listeners.

    TCP uses SO_REUSEADDR to permit normal restarts when
    closed connections remain in TIME_WAIT.

    An actual listening socket must still be acquired.

    UDP deliberately retains exclusive bind semantics.
    SO_REUSEPORT is never enabled.
    """

    kinds = [socket.SOCK_STREAM]

    if udp:
        kinds.append(socket.SOCK_DGRAM)

    for kind in kinds:

        try:

            with socket.socket(
                socket.AF_INET, kind
            ) as probe:

                if kind == socket.SOCK_STREAM:

                    probe.setsockopt(
                        socket.SOL_SOCKET,
                        socket.SO_REUSEADDR,
                        1,
                    )

                probe.bind(
                    ("0.0.0.0", port)
                )

                if kind == socket.SOCK_STREAM:

                    probe.listen(1)

        except OSError:

            return False

    return True


def check_integer(config, key, minimum, maximum):

    value = config.get(key)

    if (
        type(value) is not int
        or not minimum <= value <= maximum
    ):

        raise FrozenWriterError(
            "Invalid Core field: " + key
        )

    return value


def check_download_directory(value):

    if not isinstance(value, str) or not value:

        raise FrozenWriterError(
            "Missing download directory"
        )

    directory = Path(value)

    if (
        not directory.is_absolute()
        or not directory.is_dir()
        or not os.access(
            directory,
            os.R_OK | os.W_OK | os.X_OK,
        )
    ):

        raise FrozenWriterError(
            "Download directory unavailable"
        )

    return directory


def validate_storage(current, target):

    directory = check_download_directory(
        target.get("download-dir")
    )

    changed = any(
        current.get(key) != target.get(key)
        for key in (
            "download-dir",
            "incomplete-dir",
            "incomplete-dir-enabled",
        )
    )

    if (
        changed
        and current.get("incomplete-dir-enabled")
        and current.get("incomplete-dir")
    ):

        previous = Path(
            current["incomplete-dir"]
        )

        if not previous.is_dir():

            raise FrozenWriterError(
                "Previous incomplete directory unavailable"
            )

        try:

            nonempty = any(previous.iterdir())

        except OSError:

            raise FrozenWriterError(
                "Unable to inspect incomplete directory"
            ) from None

        if nonempty:

            raise FrozenWriterError(
                "Previous incomplete directory is not empty"
            )

    if not target.get("incomplete-dir-enabled"):

        return None

    value = target.get("incomplete-dir")

    if not isinstance(value, str) or not value:

        raise FrozenWriterError(
            "Missing incomplete directory"
        )

    incomplete = Path(value)

    if not incomplete.is_absolute():

        raise FrozenWriterError(
            "Incomplete directory must be absolute"
        )

    if incomplete.resolve() == directory.resolve():

        raise FrozenWriterError(
            "Download and incomplete directories overlap"
        )

    parent = incomplete

    while not parent.exists():

        parent = parent.parent

    if (
        not parent.is_dir()
        or not os.access(
            parent,
            os.W_OK | os.X_OK,
        )
    ):

        raise FrozenWriterError(
            "Incomplete directory unavailable"
        )

    return incomplete


def validate_target(
    current,
    target,
    patch,
    port_probe=port_available,
):

    rpc = check_integer(
        target, "rpc-port", 1024, 65535
    )

    peer = check_integer(
        target, "peer-port", 1024, 65535
    )

    if rpc == peer:

        raise FrozenWriterError(
            "RPC and peer ports must differ"
        )

    # The Core must already be stopped.
    # Check both target listeners, even when the
    # requested change does not modify their ports.

    if not port_probe(rpc, udp=False):

        raise FrozenWriterError(
            "Target RPC port unavailable"
        )

    if not port_probe(peer, udp=True):

        raise FrozenWriterError(
            "Target peer port unavailable"
        )

    if target.get("rpc-enabled") is not True:

        raise FrozenWriterError(
            "RPC service must remain enabled"
        )

    if (
        target.get(
            "rpc-authentication-required"
        ) is not True
    ):

        raise FrozenWriterError(
            "RPC authentication must remain enabled"
        )

    if target.get("rpc-url") != "/transmission/":

        raise FrozenWriterError(
            "Unexpected RPC URL"
        )

    if (
        "peer-port" in patch
        or "peer-port-random-on-start" in patch
    ) and target.get("peer-port-random-on-start") is not False:

        raise FrozenWriterError(
            "Explicit peer port changes require fixed port mode"
        )

    for key in (
        "rpc-username",
        "rpc-password",
    ):

        if (
            not isinstance(target.get(key), str)
            or not target[key]
            or target[key] != current.get(key)
        ):

            raise FrozenWriterError(
                "Invalid or changed Core credentials"
            )

    limits = {
        "cache-size-mb": (4, 4096),
        "peer-limit-global": (10, 5000),
        "peer-limit-per-torrent": (5, 1000),
        "download-queue-size": (1, 100),
        "upload-slots-per-torrent": (1, 100),
    }

    # Apply existing management limits to authorized
    # performance changes, not unrelated user settings.

    for key, limits_pair in limits.items():

        if key in patch:

            check_integer(
                target,
                key,
                *limits_pair,
            )

    if (
        "peer-limit-global" in patch
        or "peer-limit-per-torrent" in patch
    ):

        global_peers = target.get(
            "peer-limit-global", 200
        )

        torrent_peers = target.get(
            "peer-limit-per-torrent", 50
        )

        if (
            type(global_peers) is not int
            or type(torrent_peers) is not int
            or torrent_peers > global_peers
        ):

            raise FrozenWriterError(
                "Invalid peer limit relationship"
            )

    if any(
        key in patch
        for key in (
            "download-dir",
            "incomplete-dir",
            "incomplete-dir-enabled",
        )
    ):

        return validate_storage(current, target)

    # Unrelated updates must not access storage mounts
    # or create incomplete directories.

    return None


def atomic_write(path, data):

    path = Path(path)

    directory = path.parent

    if directory.is_symlink():

        raise FrozenWriterError(
            "Unsafe settings directory"
        )

    info = directory.stat()

    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) != 0o700
    ):

        raise FrozenWriterError(
            "Unsafe settings directory permissions"
        )

    encoded = (
        json.dumps(
            data,
            ensure_ascii=False,
            indent=4,
            allow_nan=False,
        ) + "\n"
    ).encode("utf-8")

    if len(encoded) > MAX_SETTINGS_SIZE:

        raise FrozenWriterError(
            "Target settings exceed size limit"
        )

    fd, name = tempfile.mkstemp(
        prefix=".settings-frozen-",
        dir=directory,
    )

    temporary = Path(name)

    try:

        with os.fdopen(fd, "wb") as output:

            os.fchmod(
                output.fileno(),
                0o600,
            )

            output.write(encoded)
            output.flush()

            os.fsync(output.fileno())

        os.replace(
            temporary,
            path,
        )

        directory_fd = os.open(
            directory,
            os.O_RDONLY
            | os.O_DIRECTORY
            | os.O_NOFOLLOW,
        )

        try:

            os.fsync(directory_fd)

        finally:

            os.close(directory_fd)

    finally:

        temporary.unlink(missing_ok=True)


def prepare(
    settings_path,
    core_plan,
    port_probe=port_available,
):

    patch = PATCH[
        "validate_plan_patch"
    ](core_plan)

    current = load_settings(
        settings_path
    )

    target = PATCH["merge_plan"](
        current,
        core_plan,
    )

    incomplete = validate_target(
        current,
        target,
        patch,
        port_probe=port_probe,
    )

    return current, target, incomplete


def same_configuration(left, right):

    return json.dumps(
        left,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ) == json.dumps(
        right,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )


def apply_frozen(
    settings_path,
    core_plan,
    port_probe=port_available,
):

    settings_path = Path(settings_path)

    patch = PATCH[
        "validate_plan_patch"
    ](core_plan)

    if not patch:

        return {
            "written": False,
            "changed_keys": [],
        }

    current, target, incomplete = prepare(
        settings_path,
        core_plan,
        port_probe=port_probe,
    )

    # Detect configuration changes occurring during
    # validation before performing persistent writes.

    latest = load_settings(settings_path)

    if not same_configuration(latest, current):

        raise FrozenWriterError(
            "Settings changed during frozen validation"
        )

    if same_configuration(target, current):

        return {
            "written": False,
            "changed_keys": [],
        }

    if incomplete is not None:

        # Match the original manager's directory
        # creation behavior. Never delete user data.

        incomplete.mkdir(
            parents=True,
            exist_ok=True,
        )

        if not os.access(
            incomplete,
            os.W_OK | os.X_OK,
        ):

            raise FrozenWriterError(
                "Incomplete directory is not writable"
            )

    if not same_configuration(load_settings(settings_path), current):

        raise FrozenWriterError(
            "Settings changed before frozen write"
        )

    atomic_write(
        settings_path,
        target,
    )

    verified = load_settings(
        settings_path
    )

    if not same_configuration(verified, target):

        raise FrozenWriterError(
            "Frozen settings verification failed"
        )

    return {
        "written": True,
        "changed_keys": PATCH[
            "changed_keys"
        ](current, target),
    }
