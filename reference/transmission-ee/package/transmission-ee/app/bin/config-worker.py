#!/usr/bin/env python3

"""Trusted local configuration worker.

This program is intended for a dedicated process running
under the Transmission EE application account.

It is not an HTTP server and must not be exposed directly
to untrusted users.

Requests and responses use JSON over stdin/stdout.
"""

import contextlib
import json
import os
import pwd
import re
import runpy
import stat
import sys

from pathlib import Path


BASE = Path(__file__).resolve().parent

HOST_PATH = (
    "/usr/local/bin:/usr/bin:"
    "/bin:/usr/sbin:/sbin"
)

MAX_REQUEST_SIZE = 65536
MAX_FIELD_SIZE = 8192

TOKEN_PATTERN = re.compile(
    r"^[A-Za-z0-9_-]{43}$"
)


class WorkerError(ValueError):
    """Fixed, safe worker error."""


def reject_duplicate_keys(items):

    result = {}

    for key, value in items:

        if key in result:

            raise WorkerError(
                "duplicate_json_field"
            )

        result[key] = value

    return result


def reject_constant(value):

    raise WorkerError(
        "invalid_json_constant"
    )


def load_request(stream):

    raw = stream.read(
        MAX_REQUEST_SIZE + 1
    )

    if len(raw) > MAX_REQUEST_SIZE:

        raise WorkerError(
            "request_too_large"
        )

    try:

        return json.loads(
            raw,
            object_pairs_hook=reject_duplicate_keys,
            parse_constant=reject_constant,
        )

    except WorkerError:

        raise

    except (ValueError, UnicodeError, RecursionError):

        raise WorkerError(
            "invalid_json_request"
        ) from None


def native_fields(base=BASE):

    adapter = runpy.run_path(
        str(base / "wizard-input.py")
    )

    return (
        adapter["supported_v2_fields"]()
        - {
            "wizard_v2_account_action",
            "wizard_v2_rpc_username",
            "wizard_v2_new_password",
        }
    )


def validate_request(document, allowed):

    if not isinstance(document, dict):

        raise WorkerError(
            "invalid_request_structure"
        )

    operation = document.get("operation")

    if operation not in ("preview", "apply"):

        raise WorkerError(
            "unsupported_operation"
        )

    expected = {
        "operation",
        "request",
    }

    if "gateway_request" in document:

        expected.add("gateway_request")

    if operation == "apply":

        permitted = expected | {
            "confirmation"
        }

        if (
            not expected <= set(document)
            or not set(document) <= permitted
        ):

            raise WorkerError(
                "invalid_request_fields"
            )

    elif set(document) != expected:

        raise WorkerError(
            "invalid_request_fields"
        )

    request = document["request"]

    if not isinstance(request, dict):

        raise WorkerError(
            "invalid_configuration_request"
        )

    if not set(request) <= allowed:

        raise WorkerError(
            "unsupported_configuration_field"
        )

    for key, value in request.items():

        if (
            type(value) is not str
            or len(value) > MAX_FIELD_SIZE
            or "\x00" in value
        ):

            raise WorkerError(
                "invalid_configuration_value"
            )

    confirmation = document.get(
        "confirmation"
    )

    if confirmation is not None:

        if (
            not isinstance(confirmation, str)
            or TOKEN_PATTERN.fullmatch(
                confirmation
            ) is None
        ):

            raise WorkerError(
                "invalid_confirmation"
            )

    result = {
        "operation": operation,
        "request": dict(request),
        "confirmation": confirmation,
    }

    if "gateway_request" in document:

        structured = document["gateway_request"]

        if type(structured) is not dict:

            raise WorkerError(
                "invalid_gateway_request"
            )

        engine = runpy.run_path(
            str(BASE / "gateway-settings-v2.py")
        )

        try:

            payload = json.dumps(
                structured,
                ensure_ascii=False,
                allow_nan=False,
            ).encode("utf-8")

            if len(payload) > MAX_REQUEST_SIZE:

                raise ValueError("Request too large")

            result["gateway_request"] = (
                engine["normalize_request"](structured)
            )

        except (
            ValueError,
            TypeError,
            KeyError,
            UnicodeError,
            RecursionError,
        ):

            raise WorkerError(
                "invalid_gateway_request"
            ) from None

    return result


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



def validate_runtime(
    platform,
    base=BASE,
    uid=None,
):

    if uid is None:

        uid = os.geteuid()

    if uid == 0:

        raise WorkerError(
            "root_execution_forbidden"
        )

    try:

        app = Path(
            platform["TRIM_APPDEST"]
        ).resolve(strict=True)

        root = Path(
            platform["TRIM_PKGVAR"]
        ).resolve(strict=True)

    except (KeyError, ValueError, OSError):

        raise WorkerError(
            "invalid_platform_environment"
        ) from None

    if (
        not app.is_dir()
        or not root.is_dir()
        or app / "bin" != Path(base).resolve()
        or app == root
    ):

        raise WorkerError(
            "invalid_application_paths"
        )

    config = root / "config"
    settings = config / "settings.json"

    for path, directory in (
        (root, True),
        (config, True),
        (settings, False),
    ):

        try:

            info = path.lstat()

        except OSError:

            raise WorkerError(
                "configuration_unavailable"
            ) from None

        if directory:

            correct_type = stat.S_ISDIR(
                info.st_mode
            )

        else:

            correct_type = (
                stat.S_ISREG(info.st_mode)
                and info.st_nlink == 1
            )

        if (
            not correct_type
            or info.st_uid != uid
            or (
                not fnos_root_permissions(path, info)
                if path == root
                else bool(info.st_mode & 0o022)
            )
        ):

            raise WorkerError(
                "unsafe_configuration_permissions"
            )

    return app, root


def clean_environment(
    platform,
    app,
    root,
    home,
):

    result = {}

    for key in (
        "TRIM_DATA_SHARE_PATHS",
        "TRIM_APPNAME",
        "TRIM_APP_STATUS",
        "TRIM_APPVER",
        "TRIM_APPARCH",
        "TRIM_USERNAME",
        "LANG",
        "LC_ALL",
        "TZ",
    ):

        value = platform.get(key)

        if (
            isinstance(value, str)
            and "\x00" not in value
        ):

            result[key] = value

    result.update({
        "PATH": HOST_PATH,
        "HOME": str(home),
        "TRIM_APPDEST": str(app),
        "TRIM_PKGVAR": str(root),
        "PYTHONNOUSERSITE": "1",
    })

    return result


def dispatch(document, coordinator, allowed):

    request = validate_request(
        document,
        allowed,
    )

    options = {}

    if "gateway_request" in request:

        options["gateway_request"] = (
            request["gateway_request"]
        )

    if request["operation"] == "preview":

        result = coordinator.preview(
            request["request"],
            **options,
        )

    else:

        result = coordinator.apply(
            request["request"],
            request["confirmation"],
            **options,
        )

    return {
        "ok": True,
        "result": result,
    }



@contextlib.contextmanager
def isolate_stdout():

    """Reserve stdout for the final JSON response.

    Redirect both Python stdout and operating-system
    file descriptor 1 to stderr during execution.
    The saved JSON descriptor must not be inherited
    by subprocesses.
    """

    sys.stdout.flush()
    sys.stderr.flush()

    saved = os.dup(1)

    try:

        os.set_inheritable(saved, False)

        os.dup2(2, 1)

        with contextlib.redirect_stdout(sys.stderr):

            yield

    finally:

        try:

            sys.stderr.flush()

        finally:

            try:

                os.dup2(saved, 1)

            finally:

                os.close(saved)


def emit(document):

    print(
        json.dumps(
            document,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ),
        flush=True,
    )


def main():

    os.umask(0o077)

    if os.geteuid() == 0:

        emit({
            "ok": False,
            "error": "root_execution_forbidden",
        })

        return 1

    try:

        platform = dict(os.environ)

        app, root = validate_runtime(
            platform
        )

        account = pwd.getpwuid(
            os.geteuid()
        )

        environment = clean_environment(
            platform,
            app,
            root,
            account.pw_dir,
        )

        # Safe because this program runs as a dedicated
        # single-purpose process, not as an HTTP thread.

        os.environ.clear()
        os.environ.update(environment)

        os.chdir(root)

        document = load_request(
            sys.stdin.buffer
        )

        allowed = native_fields()

        # Validate before loading transaction modules.

        validate_request(
            document,
            allowed,
        )

        # stdout is reserved for the JSON result.
        # Existing transaction status messages use stderr.

        with isolate_stdout():

            module = runpy.run_path(
                str(
                    BASE
                    / "config-authorized-transaction.py"
                )
            )

            coordinator = module[
                "AuthorizedTransaction"
            ](
                root,
                BASE,
                platform_environment=environment,
            )

            result = dispatch(
                document,
                coordinator,
                allowed,
            )

        emit(result)

        return 0

    except WorkerError as exc:

        emit({
            "ok": False,
            "error": str(exc),
        })

    except Exception as exc:

        # Do not expose submitted values, tokens,
        # settings contents or internal exceptions.

        emit({
            "ok": False,
            "error": "configuration_operation_failed",
            "category": type(exc).__name__,
        })

    return 1


if __name__ == "__main__":

    sys.exit(main())
