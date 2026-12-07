#!/usr/bin/env python3

"""Internal frozen Schema v2 writer.

The trusted transaction caller must continuously
hold lifecycle.lock and authorize the frozen plan.

This module intentionally provides no public CLI.
"""

import copy
import json
import os
import runpy
import stat
import tempfile

from datetime import datetime
from pathlib import Path


BASE = Path(__file__).resolve().parent

BRIDGE = runpy.run_path(
    str(BASE / "gateway-planner-v2.py")
)

COMPAT = BRIDGE["COMPAT"]
ERROR = BRIDGE["ERROR"]

MAX_SIZE = 1024 * 1024


def require(condition, message):

    if not condition:
        raise ERROR(message)


def check_directory(path):

    path = Path(path)

    info = path.lstat()

    require(
        stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.geteuid()
        and not info.st_mode & 0o022,
        "Unsafe Gateway configuration directory",
    )


def read_bytes(path):

    path = Path(path)

    try:

        fd = os.open(
            path,
            os.O_RDONLY
            | os.O_NOFOLLOW
            | os.O_NONBLOCK
            | os.O_CLOEXEC,
        )

    except FileNotFoundError:

        return None

    with os.fdopen(fd, "rb") as stream:

        info = os.fstat(stream.fileno())

        require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.geteuid()
            and info.st_nlink == 1
            and not info.st_mode & 0o022,
            "Unsafe Gateway configuration file",
        )

        payload = stream.read(MAX_SIZE + 1)

    require(
        len(payload) <= MAX_SIZE,
        "Gateway configuration too large",
    )

    return payload


def parse_json(payload):

    def unique_pairs(pairs):

        result = {}

        for key, value in pairs:

            require(
                key not in result,
                "Duplicate configuration property",
            )

            result[key] = value

        return result

    def reject_constant(value):

        raise ERROR(
            "Invalid configuration JSON constant"
        )

    result = json.loads(
        payload.decode("utf-8"),
        object_pairs_hook=unique_pairs,
        parse_constant=reject_constant,
    )

    require(
        type(result) is dict,
        "Invalid Gateway configuration object",
    )

    return result


def serialize(document):

    return (
        json.dumps(
            document,
            ensure_ascii=False,
            indent=4,
            allow_nan=False,
        ) + "\n"
    ).encode("utf-8")


def validate_transition(
    current,
    target,
):

    target = BRIDGE[
        "validate_target"
    ](target)

    require(
        target["schema_version"] == 2,
        "Frozen writer requires Schema v2 target",
    )

    if current is None:

        return target

    if "schema_version" in current:

        current = BRIDGE[
            "validate_target"
        ](current)

        for key in (
            "application",
            "authentication",
        ):

            require(
                current[key] == target[key],
                "Protected Gateway identity changed",
            )

        for key in (
            "host",
            "entry",
            "adapter",
        ):

            require(
                current["upstream"][key]
                == target["upstream"][key],
                "Protected upstream changed",
            )

    else:

        BRIDGE["READER"][
            "normalize"
        ](current)

    return target


def write_atomic(path, payload):

    path = Path(path)

    fd, name = tempfile.mkstemp(
        prefix=".gateway-frozen-",
        dir=path.parent,
    )

    try:

        with os.fdopen(fd, "wb") as stream:

            os.fchmod(
                stream.fileno(),
                0o600,
            )

            stream.write(payload)
            stream.flush()

            os.fsync(
                stream.fileno()
            )

        os.replace(name, path)

        dfd = os.open(
            path.parent,
            os.O_RDONLY
            | os.O_DIRECTORY
            | os.O_CLOEXEC,
        )

        try:

            os.fsync(dfd)

        finally:

            os.close(dfd)

    finally:

        if os.path.exists(name):

            os.unlink(name)


def apply_frozen(
    path,
    target,
    expected_bytes,
):

    path = Path(path)

    require(
        path.name == "gateway.json",
        "Invalid Gateway target filename",
    )

    check_directory(path.parent)

    current_bytes = read_bytes(path)

    require(
        current_bytes == expected_bytes,
        "Gateway configuration changed after snapshot",
    )

    current = (
        parse_json(current_bytes)
        if current_bytes is not None
        else None
    )

    target = validate_transition(
        current,
        copy.deepcopy(target),
    )

    if current == target:

        return False

    payload = serialize(target)

    require(
        len(payload) <= MAX_SIZE,
        "Frozen Gateway target too large",
    )

    if current_bytes is not None:

        stamp = datetime.now().strftime(
            "%Y%m%d-%H%M%S-%f"
        )

        backup = path.with_name(
            f"gateway-backup-{stamp}.json"
        )

        require(
            not backup.exists()
            and not backup.is_symlink(),
            "Gateway backup collision",
        )

        write_atomic(
            backup,
            current_bytes,
        )

    require(
        read_bytes(path) == current_bytes,
        "Gateway changed before frozen write",
    )

    write_atomic(path, payload)

    require(
        read_bytes(path) == payload,
        "Frozen Gateway write verification failed",
    )

    # Match the existing routine backup policy.
    # Transaction recovery directories are excluded.

    try:

        backups = sorted(
            (
                item
                for item in path.parent.glob(
                    "gateway-backup-*.json"
                )
                if item.is_file()
                and not item.is_symlink()
            ),
            key=lambda item: item.name,
            reverse=True,
        )

        for item in backups[10:]:

            item.unlink()

    except OSError:

        pass

    return True
