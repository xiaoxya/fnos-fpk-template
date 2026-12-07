#!/usr/bin/env python3

"""Shared lock entry for Core and Gateway service controls.

Independent mutations acquire a lifecycle lock.

Internal mutations validate their inherited descriptor.

Read-only status operations remain lock independent.

Automatic transaction cleanup and rollback are not enabled.
"""

import os
import runpy
import sys

from pathlib import Path


BASE = Path(__file__).resolve().parent

LOCK_ENV = "FNOS_MUTATION_LOCK_FD"

MUTATING = {
    "service-control": frozenset({
        "start",
        "stop",
        "restart",
        "core-start",
        "core-stop",
    }),
    "gateway-control": frozenset({
        "start",
        "stop",
        "restart",
    }),
}

RECOVERY_GATED = frozenset({
    "start",
    "restart",
    "core-start",
})


class ServiceEntryError(RuntimeError):
    pass


def validate_operation(controller, operation):

    if controller not in MUTATING:
        raise ServiceEntryError(
            "Unknown service controller"
        )

    if operation not in MUTATING[controller]:
        raise ServiceEntryError(
            "Unknown service mutation"
        )


def runtime_root(environment):

    app = Path(
        environment["TRIM_APPDEST"]
    ).resolve(strict=True)

    root = Path(
        environment["TRIM_PKGVAR"]
    ).resolve(strict=True)

    if app / "bin" != BASE:
        raise ServiceEntryError(
            "Application directory mismatch"
        )

    if not root.is_dir():
        raise ServiceEntryError(
            "Application data directory unavailable"
        )

    return root


def require_recovery_clear(root, operation):

    if operation not in RECOVERY_GATED:
        return

    recovery = runpy.run_path(
        str(BASE / "transaction-recovery.py")
    )

    status = recovery[
        "recovery_plan"
    ](root).get("status")

    if status == "clean":
        return

    messages = {
        "cleanup-required":
            "Terminal transaction cleanup required",
        "recovery-required":
            "Configuration transaction recovery required",
        "blocked":
            "Transaction recovery requires manual review",
    }

    raise ServiceEntryError(
        messages.get(
            status,
            "Unknown transaction recovery state",
        )
    )


def clean_environment(environment):

    result = dict(environment)

    for name in (
        "LD_LIBRARY_PATH",
        "LD_PRELOAD",
        "BASH_ENV",
        "ENV",
        LOCK_ENV,
    ):
        result.pop(name, None)

    result["PATH"] = (
        "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    )

    return result


def validate_inherited(root, mutation, environment):

    descriptor = mutation[
        "inherited_descriptor"
    ](
        root,
        environment,
    )

    if descriptor is None:
        raise ServiceEntryError(
            "Missing inherited lifecycle lock"
        )

    return descriptor


def execute(
    mode,
    controller,
    operation,
    environment=None,
):

    environment = (
        dict(os.environ)
        if environment is None
        else dict(environment)
    )

    validate_operation(controller, operation)

    root = runtime_root(environment)

    mutation = runpy.run_path(
        str(BASE / "mutation-process.py")
    )

    if mode == "validate":

        validate_inherited(
            root,
            mutation,
            environment,
        )

        return 0

    if mode != "acquire":
        raise ServiceEntryError(
            "Unknown service lock operation"
        )

    if LOCK_ENV in environment:
        raise ServiceEntryError(
            "Unexpected inherited lifecycle descriptor"
        )

    launcher = BASE / controller

    if not launcher.is_file():
        raise ServiceEntryError(
            "Service controller missing"
        )

    with mutation["acquire_lock"](
        root
    ) as descriptor:

        # Public operation only. An internal transaction
        # must not be blocked by its own journal.

        require_recovery_clear(
            root,
            operation,
        )

        child_environment = mutation[
            "mutation_environment"
        ](
            root,
            descriptor,
            clean_environment(environment),
        )

        os.set_inheritable(
            descriptor,
            True,
        )

        try:

            os.execve(
                "/bin/bash",
                [
                    "/bin/bash",
                    str(launcher),
                    operation,
                ],
                child_environment,
            )

        finally:

            os.set_inheritable(
                descriptor,
                False,
            )


def main():

    os.umask(0o077)

    try:

        if len(sys.argv) != 4:
            raise ServiceEntryError(
                "Invalid service entry arguments"
            )

        return execute(
            sys.argv[1],
            sys.argv[2],
            sys.argv[3],
        )

    except ServiceEntryError as exc:

        print(
            "[FAIL]",
            str(exc),
            file=sys.stderr,
        )

        return 1

    except Exception as exc:

        # Avoid logging environment values or credentials.

        print(
            "[FAIL] Service lock operation failed:",
            type(exc).__name__,
            file=sys.stderr,
        )

        return 1


if __name__ == "__main__":

    sys.exit(main())
