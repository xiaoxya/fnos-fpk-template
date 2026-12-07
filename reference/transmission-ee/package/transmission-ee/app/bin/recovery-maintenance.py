#!/usr/bin/env python3

"""Explicit offline transaction maintenance.

Inspect:
    Read-only recovery status.

Cleanup-terminal:
    Remove validated terminal transaction records only.

The operator must independently ensure that the application
and all legacy mutation processes have stopped.

An exclusive lifecycle lock does not prove that unbound
historical processes have exited.

Automatic cleanup and automatic crash rollback remain disabled.
"""

import argparse
import json
import os
import runpy
import sys

from pathlib import Path


BASE = Path(__file__).resolve().parent

LOCK_ENV = "FNOS_MUTATION_LOCK_FD"

MUTATION = runpy.run_path(
    str(BASE / "mutation-process.py")
)

RECOVERY = runpy.run_path(
    str(BASE / "transaction-recovery.py")
)


class MaintenanceError(RuntimeError):
    pass


def runtime_root(environment):

    app = Path(
        environment["TRIM_APPDEST"]
    ).resolve(strict=True)

    root = Path(
        environment["TRIM_PKGVAR"]
    ).resolve(strict=True)

    if app / "bin" != BASE:

        raise MaintenanceError(
            "Application directory mismatch"
        )

    return root


def inspect(root):

    plan = RECOVERY["recovery_plan"](root)

    return {
        "status": plan["status"],
        "cleanup": plan.get("cleanup", []),
    }


def require_offline_records_clear(root):

    records = (
        root / "app.pid",
        root / "gateway.pid",
        BASE.parent / "transmission-gateway.sock",
    )

    for record in records:

        if record.exists() or record.is_symlink():

            raise MaintenanceError(
                "Service runtime records remain; "
                "stop and verify services first"
            )


def cleanup_terminal(
    root,
    *,
    offline_confirmed=False,
    timeout=120,
):

    if offline_confirmed is not True:

        raise MaintenanceError(
            "Explicit offline confirmation required"
        )

    if LOCK_ENV in os.environ:

        raise MaintenanceError(
            "Unexpected inherited lifecycle lock"
        )

    with MUTATION["acquire_lock"](
        root,
        timeout=timeout,
    ) as descriptor:

        MUTATION["mutation_environment"](
            root,
            descriptor,
            {},
        )

        require_offline_records_clear(root)

        plan = RECOVERY["recovery_plan"](root)

        if plan["status"] not in {
            "clean",
            "cleanup-required",
        }:

            raise MaintenanceError(
                "Nonterminal or unsafe transaction; "
                "manual recovery review required"
            )

        result = RECOVERY["cleanup_only"](root)

        final = RECOVERY["recovery_plan"](root)

        if final["status"] != "clean":

            raise MaintenanceError(
                "Terminal cleanup incomplete"
            )

        return {
            "status": "clean",
            "cleaned": result["cleaned"],
        }


def main():

    os.umask(0o077)

    parser = argparse.ArgumentParser(
        description="Transmission EE recovery maintenance"
    )

    parser.add_argument(
        "operation",
        choices=(
            "inspect",
            "cleanup-terminal",
        ),
    )

    parser.add_argument(
        "--offline-confirmed",
        action="store_true",
        help=(
            "Confirm independently that services and "
            "all configuration mutation processes "
            "have stopped"
        ),
    )

    args = parser.parse_args()

    try:

        root = runtime_root(os.environ)

        if args.operation == "inspect":

            result = inspect(root)

        else:

            result = cleanup_terminal(
                root,
                offline_confirmed=args.offline_confirmed,
            )

        print(
            json.dumps(
                result,
                ensure_ascii=False,
                sort_keys=True,
            )
        )

        return 0

    except MaintenanceError as exc:

        print(
            "[FAIL]",
            str(exc),
            file=sys.stderr,
        )

        return 1

    except Exception as exc:

        print(
            "[FAIL] Recovery maintenance failed:",
            type(exc).__name__,
            file=sys.stderr,
        )

        return 1


if __name__ == "__main__":

    sys.exit(main())
