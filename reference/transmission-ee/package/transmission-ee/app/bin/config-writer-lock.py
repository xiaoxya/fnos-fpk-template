#!/usr/bin/env python3

"""Shared lifecycle lock for configuration writer entry points."""

import os
import runpy

from contextlib import contextmanager
from pathlib import Path


BASE = Path(__file__).resolve().parent

LOCK_ENV = "FNOS_MUTATION_LOCK_FD"

MUTATION = runpy.run_path(
    str(BASE / "mutation-process.py")
)


class WriterLockError(RuntimeError):
    pass


def ensure_recovery_clear(root):

    recovery = runpy.run_path(
        str(BASE / "transaction-recovery.py")
    )

    plan = recovery["recovery_plan"](root)

    if plan.get("status") != "clean":

        raise WriterLockError(
            "Pending transaction requires recovery review"
        )


def ensure_no_service_records(root):

    # Independent direct configuration writes are
    # maintenance operations, not running-service
    # configuration transactions.

    for filename in (
        "app.pid",
        "gateway.pid",
    ):

        path = root / filename

        if path.exists() or path.is_symlink():

            raise WriterLockError(
                "Stop services before independent configuration write"
            )

    socket = (
        BASE.parent
        / "transmission-gateway.sock"
    )

    if socket.exists() or socket.is_symlink():

        raise WriterLockError(
            "Gateway socket requires safe cleanup"
        )


@contextmanager
def writer_lock(
    root,
    operation,
    *,
    timeout=120,
):

    root = Path(root).resolve(strict=True)

    if operation not in {
        "install",
        "apply",
        "backup",
        "rotate",
    }:

        raise WriterLockError(
            "Unsupported writer operation"
        )

    # Internal callers already own the lock.
    # Never reacquire it or reject a valid active
    # transaction solely because a journal exists.

    if LOCK_ENV in os.environ:

        descriptor = MUTATION[
            "inherited_descriptor"
        ](root)

        if descriptor is None:

            raise WriterLockError(
                "Invalid inherited lifecycle lock"
            )

        yield descriptor

        return

    # Independent maintenance operations acquire
    # their own lifecycle lock.

    with MUTATION["acquire_lock"](
        root,
        timeout=timeout,
    ) as descriptor:

        ensure_recovery_clear(root)

        if operation in {
            "install",
            "apply",
        }:

            ensure_no_service_records(root)

        yield descriptor
