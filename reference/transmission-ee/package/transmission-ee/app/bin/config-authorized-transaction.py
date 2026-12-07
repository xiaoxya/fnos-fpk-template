#!/usr/bin/env python3

"""Internal configuration authorization coordinator.

The caller must be trusted and authenticated.

This module intentionally provides no public CLI or HTTP
endpoint. Do not call it while already holding lifecycle.lock.

Preview and apply each acquire the application lifecycle
lock. Apply keeps the lock from planning and confirmation
consumption until transaction execution completes.
"""

import contextlib
import fcntl
import json
import math
import os
import runpy
import stat
import subprocess
import sys
import time

from pathlib import Path


BASE = Path(__file__).resolve().parent

HOST_PATH = (
    "/usr/local/bin:/usr/bin:"
    "/bin:/usr/sbin:/sbin"
)

LOCK_TIMEOUT = 120


class CoordinatorError(RuntimeError):
    """Safe configuration coordination failure."""


class LifecycleLockTimeout(CoordinatorError):
    """Application lifecycle lock acquisition timed out."""


@contextlib.contextmanager
def lifecycle_lock(root, timeout=LOCK_TIMEOUT):

    root = Path(root).resolve()

    if not root.is_dir():

        raise CoordinatorError(
            "Application data directory missing"
        )

    if (
        not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or not 0 <= timeout <= LOCK_TIMEOUT
    ):

        raise CoordinatorError(
            "Invalid lifecycle lock timeout"
        )

    path = root / "lifecycle.lock"

    fd = os.open(
        path,
        os.O_RDWR
        | os.O_CREAT
        | os.O_NOFOLLOW
        | os.O_NONBLOCK
        | os.O_CLOEXEC,
        0o600,
    )

    try:

        info = os.fstat(fd)

        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_uid != os.geteuid()
            or info.st_mode & 0o022
        ):

            raise CoordinatorError(
                "Unsafe lifecycle lock file"
            )

        deadline = (
            time.monotonic() + timeout
        )

        while True:

            try:

                fcntl.flock(
                    fd,
                    fcntl.LOCK_EX
                    | fcntl.LOCK_NB,
                )

                break

            except BlockingIOError:

                remaining = (
                    deadline
                    - time.monotonic()
                )

                if remaining <= 0:

                    raise LifecycleLockTimeout(
                        "Application lifecycle lock busy"
                    ) from None

                time.sleep(
                    min(0.05, remaining)
                )

        yield fd

    finally:

        os.close(fd)


def planner_environment(
    root,
    base,
    platform_environment,
    request,
):

    root = Path(root).resolve()
    base = Path(base).resolve()

    result = {}

    # Do not inherit arbitrary environment variables.
    # Only reviewed platform metadata is forwarded.

    for key in (
        "TRIM_DATA_SHARE_PATHS",
        "TRIM_APPNAME",
        "TRIM_APP_STATUS",
        "TRIM_APPVER",
        "TRIM_APPARCH",
        "TRIM_USERNAME",
        "HOME",
        "LANG",
        "LC_ALL",
        "TZ",
    ):

        value = platform_environment.get(key)

        if isinstance(value, str):

            result[key] = value

    result.update({
        "PATH": HOST_PATH,
        "TRIM_APPDEST": str(base.parent),
        "TRIM_PKGVAR": str(root),
        "PYTHONNOUSERSITE": "1",
    })

    for key, value in request.items():

        if (
            not isinstance(key, str)
            or not key.startswith("wizard_")
            or not isinstance(value, str)
            or "\x00" in value
        ):

            raise CoordinatorError(
                "Invalid normalized planner input"
            )

        if key in (
            "wizard_rpc_username",
            "wizard_rpc_password",
        ):

            raise CoordinatorError(
                "Credential fields forbidden"
            )

        result[key] = value

    result["wizard_rpc_username"] = ""
    result["wizard_rpc_password"] = ""

    return result


class AuthorizedTransaction:

    def __init__(
        self,
        root,
        base=BASE,
        platform_environment=None,
        transaction_factory=None,
        clock=None,
        lock_timeout=LOCK_TIMEOUT,
    ):

        self.root = Path(root).resolve()
        self.base = Path(base).resolve()

        self.platform_environment = dict(
            platform_environment or {}
        )

        self.lock_timeout = lock_timeout

        if not self.root.is_dir():

            raise CoordinatorError(
                "Application data directory missing"
            )

        if not self.base.is_dir():

            raise CoordinatorError(
                "Application binary directory missing"
            )

        authorization = runpy.run_path(
            str(
                self.base
                / "config-authorization.py"
            )
        )

        self.ordinary_fields = authorization[
            "ORDINARY_FIELDS"
        ]

        self.authorization = authorization[
            "ConfigurationAuthorization"
        ](
            self.root,
            self.create_plan,
            clock=clock,
        )

        if transaction_factory is None:

            transaction_module = runpy.run_path(
                str(
                    self.base
                    / "config-transaction.py"
                )
            )

            transaction_factory = (
                transaction_module[
                    "Transaction"
                ]
            )

        self.transaction_factory = (
            transaction_factory
        )

    def create_transaction(self):

        return self.transaction_factory(
            self.root,
            self.base,
        )

    def create_plan(self, request):

        request = dict(request)

        gateway_request = request.pop(
            "gateway_request", None
        )

        if set(request) != self.ordinary_fields:

            raise CoordinatorError(
                "Unexpected normalized request fields"
            )

        environment = planner_environment(
            self.root,
            self.base,
            self.platform_environment,
            request,
        )

        arguments = [
            sys.executable,
            "-I",
            str(self.base / "config-planner.py"),
            "plan-json" if gateway_request is not None
            else "plan",
        ]

        options = {}

        if gateway_request is not None:

            payload = json.dumps(
                gateway_request,
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            )

            if len(payload.encode("utf-8")) > 65536:

                raise CoordinatorError(
                    "Structured Gateway request too large"
                )

            options["input"] = payload

        result = subprocess.run(
            arguments,
            **options,
            env=environment,
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=30,
        )

        if result.returncode != 0:

            # Avoid forwarding arbitrary planner output,
            # environment data or configuration values.

            raise CoordinatorError(
                "Configuration planning failed"
            )

        if len(result.stdout) > 4 * 1024 * 1024:

            raise CoordinatorError(
                "Configuration plan too large"
            )

        try:

            plan = json.loads(
                result.stdout
            )

        except ValueError:

            raise CoordinatorError(
                "Invalid planner output"
            ) from None

        # Validate the complete frozen execution contract
        # before issuing or consuming confirmation.

        self.create_transaction().validate_frozen_plan(
            plan
        )

        return plan

    def preview(self, source, gateway_request=None):

        with lifecycle_lock(
            self.root,
            timeout=self.lock_timeout,
        ):

            if gateway_request is None:

                return self.authorization.preview(source)

            return self.authorization.preview(
                source,
                gateway_request=gateway_request,
            )

    def apply(
        self,
        source,
        token=None,
        gateway_request=None,
    ):

        with lifecycle_lock(
            self.root,
            timeout=self.lock_timeout,
        ) as descriptor:

            if gateway_request is None:

                plan = self.authorization.authorize(
                    source,
                    token,
                )

            else:

                plan = self.authorization.authorize(
                    source,
                    token,
                    gateway_request=gateway_request,
                )

            if plan["transaction"] == "noop":

                return {
                    "status": "unchanged",
                    "transaction": "noop",
                }

            transaction = self.create_transaction()

            transaction.bind_mutation_lock(
                descriptor
            )

            # No independent planning is allowed here.
            #
            # The confirmation was consumed before this
            # call. A failed transaction requires a new
            # preview and confirmation.

            transaction.apply_frozen(plan)

            return {
                "status": "committed",
                "transaction": plan["transaction"],
            }
