#!/usr/bin/env python3

"""Application identity policy for generated fnOS packages."""

import grp
import os
import pwd
import re
import stat

from pathlib import Path


APP_ID_PATTERN = re.compile(
    r"[a-z][a-z0-9-]{0,62}"
)


def validate_app_id(app_id):

    if (
        not isinstance(app_id, str)
        or APP_ID_PATTERN.fullmatch(app_id) is None
    ):
        raise ValueError("Invalid package application identity")

    return app_id


def validate_owned_directory(path):

    path = Path(path)

    if not path.is_absolute():
        raise ValueError("Absolute directory required")

    info = path.lstat()

    if not stat.S_ISDIR(info.st_mode):
        raise ValueError("Invalid directory type")

    if info.st_uid != os.geteuid():
        raise ValueError("Directory owner mismatch")

    return info


def native_package_identity(path, app_id):

    app_id = validate_app_id(app_id)

    path = Path(path)

    info = validate_owned_directory(path)

    uid = os.geteuid()

    if uid == 0:
        return False

    expected = re.fullmatch(
        r"/vol[0-9]+/@appdata/"
        + re.escape(app_id),
        str(path),
    )

    if not expected:
        return False

    if stat.S_IMODE(info.st_mode) != 0o770:
        return False

    try:

        user = pwd.getpwuid(uid)
        group = grp.getgrgid(info.st_gid)

        if user.pw_name != app_id:
            return False

        if group.gr_name != app_id:
            return False

        if info.st_gid not in {
            os.getegid(),
            *os.getgroups(),
        }:
            return False

        if set(group.gr_mem) - {app_id}:
            return False

        if any(
            record.pw_gid == info.st_gid
            and record.pw_uid != uid
            for record in pwd.getpwall()
        ):
            return False

    except (KeyError, OSError):
        return False

    return True
