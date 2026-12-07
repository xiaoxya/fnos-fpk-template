#!/usr/bin/env python3

"""Inspect durable transaction recovery state.

The planning API is read-only. Terminal cleanup requires
the caller to hold the application lifecycle lock.

Active transaction restoration is deliberately not
implemented by this module version.
"""

import argparse
import json
import os
import re
import runpy
import shutil
import stat
import sys

from pathlib import Path


BASE = Path(__file__).resolve().parent

JOURNAL = runpy.run_path(
    str(BASE / "transaction-journal.py")
)

Journal = JOURNAL["Journal"]

JournalError = JOURNAL["JournalError"]

ACTIVE_PREFIX = ".config-transaction-"

CLEANUP_PREFIX = ".config-cleanup-"

SUFFIX = re.compile(
    r"[A-Za-z0-9_-]{1,128}"
)

TERMINAL = {
    "committed",
    "rolled_back",
}

KINDS = {
    "write-only",
    "gateway-only",
    "full",
}

EARLY_PHASES = {
    "prepared",
    "stopping",
}

LATE_PHASES = {
    "writing",
    "starting",
    "verifying",
}

MAX_RECORDS = 128


class RecoveryError(RuntimeError):
    pass


def require(condition, message):

    if not condition:

        raise RecoveryError(message)


def safe_root(root):

    return JOURNAL[
        "safe_directory"
    ](Path(root))


def safe_record(path):

    return JOURNAL[
        "safe_directory"
    ](
        Path(path),
        private=True,
    )


def valid_name(name, prefix):

    return (
        type(name) is str
        and name.startswith(prefix)
        and SUFFIX.fullmatch(
            name.removeprefix(prefix)
        ) is not None
    )


def blocked_record(path, reason):

    return {
        "name": path.name,
        "phase": None,
        "transaction": None,
        "decision": "manual-review",
        "reason": reason,
    }


def active_record(path):

    if not valid_name(
        path.name,
        ACTIVE_PREFIX,
    ):

        return blocked_record(
            path,
            "invalid-record-name",
        )

    try:

        journal = Journal.open(path)

        state = journal.state()

        decision = journal.recovery_decision()

        if (
            journal.phase == "rolling_back"
            and state.get("rollback_from") is None
        ):

            return blocked_record(
                path,
                "unknown-rollback-source",
            )

    except (
        JournalError,
        OSError,
        ValueError,
        TypeError,
    ):

        return blocked_record(
            path,
            "invalid-or-legacy-journal",
        )

    result = {
        "name": path.name,
        "phase": journal.phase,
        "transaction": state["transaction"],
        "decision": decision,
        "reason": None,
    }

    return result


def detached_record(path):

    if not valid_name(
        path.name,
        CLEANUP_PREFIX,
    ):

        return blocked_record(
            path,
            "invalid-cleanup-name",
        )

    try:

        safe_record(path)

        allowed_files = {
            "journal.json",
            "recovery.json",
            "settings.json",
            "gateway.json",
        }

        for child in path.iterdir():

            info = child.lstat()

            require(
                stat.S_ISREG(info.st_mode)
                and info.st_uid == os.geteuid()
                and info.st_nlink == 1
                and not info.st_mode & 0o077,
                "Unsafe detached cleanup entry",
            )

            require(
                child.name in allowed_files
                or (
                    child.name.startswith(".journal-")
                    and child.name.endswith(".tmp")
                ),
                "Unexpected detached cleanup entry",
            )

        journal_path = path / "journal.json"

        if journal_path.exists():

            document = JOURNAL["strict_json"](
                JOURNAL["read_private_file"](
                    journal_path,
                    JOURNAL["MAX_JOURNAL"],
                )
            )

            original_name = (
                ACTIVE_PREFIX
                + path.name.removeprefix(
                    CLEANUP_PREFIX
                )
            )

            original = path.parent / original_name

            JOURNAL["validate_document"](
                document,
                original,
            )

            require(
                document["phase"] in TERMINAL,
                "Detached record is not terminal",
            )

            return {
                "name": path.name,
                "phase": document["phase"],
                "transaction": document["transaction"],
                "decision": "cleanup-only",
                "reason": None,
            }

        # Recursive cleanup could have removed the journal
        # before the other files. Without terminal evidence,
        # preserve the remaining files for manual review.

        if list(path.iterdir()):

            return blocked_record(
                path,
                "missing-terminal-evidence",
            )

        return {
            "name": path.name,
            "phase": None,
            "transaction": None,
            "decision": "remove-empty-cleanup",
            "reason": None,
        }

    except (
        RecoveryError,
        JournalError,
        OSError,
        ValueError,
        TypeError,
    ):

        return blocked_record(
            path,
            "unsafe-detached-record",
        )


def inventory(root):

    root = safe_root(root)

    records = []

    for path in sorted(root.iterdir()):

        if path.name.startswith(
            ACTIVE_PREFIX
        ):

            records.append(
                active_record(path)
            )

        elif path.name.startswith(
            CLEANUP_PREFIX
        ):

            records.append(
                detached_record(path)
            )

        require(
            len(records) <= MAX_RECORDS,
            "Too many recovery records",
        )

    return records


def recovery_plan(root):

    records = inventory(root)

    manual = [
        record for record in records
        if record["decision"] == "manual-review"
    ]

    active = [
        record for record in records
        if record["decision"] == "recovery-required"
    ]

    cleanup = [
        record for record in records
        if record["decision"] in {
            "cleanup-only",
            "remove-empty-cleanup",
        }
    ]

    if manual:

        return {
            "status": "blocked",
            "reason": "manual-review-required",
            "records": records,
            "active": None,
            "cleanup": [],
        }

    if len(active) > 1:

        return {
            "status": "blocked",
            "reason": "multiple-incomplete-transactions",
            "records": records,
            "active": None,
            "cleanup": [],
        }

    if active:

        return {
            "status": "recovery-required",
            "reason": None,
            "records": records,
            "active": active[0]["name"],
            "cleanup": [
                record["name"]
                for record in cleanup
            ],
        }

    return {
        "status": (
            "cleanup-required"
            if cleanup
            else "clean"
        ),
        "reason": None,
        "records": records,
        "active": None,
        "cleanup": [
            record["name"]
            for record in cleanup
        ],
    }


def restoration_plan(journal):

    state = journal.state()

    phase = state["phase"]

    kind = state["transaction"]

    require(
        kind in KINDS,
        "Unsupported transaction type",
    )

    if phase in TERMINAL:

        return {
            "decision": "cleanup-only",
            "stop_core": False,
            "stop_gateway": False,
            "restore_files": [],
            "start_core": False,
            "start_gateway": False,
            "preserve_core": True,
            "preserve_gateway": True,
        }

    require(
        phase in (
            EARLY_PHASES
            | LATE_PHASES
            | {"rolling_back"}
        ),
        "Unsupported recovery phase",
    )

    effective_phase = phase

    if phase == "rolling_back":

        effective_phase = state.get("rollback_from")

        require(
            effective_phase in (
                EARLY_PHASES | LATE_PHASES
            ),
            "Unknown rollback source phase",
        )

    snapshots = journal.verify_snapshots(
        require_complete=(
            effective_phase in LATE_PHASES
        )
    )

    if effective_phase == "prepared":

        # No service or live configuration mutation
        # is allowed in the prepared phase.

        restore = []

        affect_core = False
        affect_gateway = False

    elif effective_phase == "stopping":

        # Live configuration writes have not begun.
        # Preserve graceful Core shutdown writeback.

        restore = []

        affect_core = (
            kind == "full"
        )

        affect_gateway = (
            kind in {
                "full",
                "gateway-only",
            }
        )

    else:

        # The original phase proves that live
        # configuration mutation may have occurred.
        # Complete verified snapshots are required.

        restore = sorted(snapshots)

        affect_core = (
            kind == "full"
        )

        affect_gateway = (
            kind in {
                "full",
                "gateway-only",
            }
        )

    return {
        "decision": "restore",
        "stop_core": affect_core,
        "stop_gateway": affect_gateway,
        "restore_files": restore,
        "start_core": (
            affect_core
            and state["core_was_running"]
        ),
        "start_gateway": (
            affect_gateway
            and state["gateway_was_running"]
        ),
        "preserve_core": not affect_core,
        "preserve_gateway": not affect_gateway,
    }


def preview(root):

    root = safe_root(root)

    result = recovery_plan(root)

    result["restoration"] = None

    if result["status"] == "recovery-required":

        journal = Journal.open(
            root / result["active"]
        )

        result["restoration"] = (
            restoration_plan(journal)
        )

    return result


def clean_detached(path):

    path = Path(path)

    record = detached_record(path)

    require(
        record["decision"] in {
            "cleanup-only",
            "remove-empty-cleanup",
        },
        "Detached cleanup requires manual review",
    )

    root = safe_root(path.parent)

    # Make the existing directory placement durable
    # before attempting terminal cleanup.

    JOURNAL["fsync_directory"](root)

    if record["decision"] == "remove-empty-cleanup":

        path.rmdir()

        JOURNAL["fsync_directory"](root)

        return

    # Delete snapshots and other metadata first.
    # Keep the terminal journal until all other
    # files have been removed successfully.

    for child in sorted(path.iterdir()):

        if child.name == "journal.json":

            continue

        child.unlink()

    JOURNAL["fsync_directory"](path)

    (path / "journal.json").unlink()

    JOURNAL["fsync_directory"](path)

    path.rmdir()

    JOURNAL["fsync_directory"](root)


def cleanup_terminal_record(path):

    """Clean one verified terminal transaction.

    Caller must hold the lifecycle operation.
    Never restore or modify live configuration.
    """

    path = Path(path)
    root = safe_root(path.parent)
    name = path.name

    require(
        name.startswith(ACTIVE_PREFIX),
        "Invalid terminal transaction path",
    )

    journal = Journal.open(path)

    require(journal.phase in TERMINAL, 'Active transaction cannot be cleaned')

    detached = root / (CLEANUP_PREFIX + name.removeprefix(ACTIVE_PREFIX))

    require(not detached.exists() and (not detached.is_symlink()), 'Cleanup destination already exists')

    JOURNAL['fsync_directory'](path)

    os.rename(path, detached)

    JOURNAL['fsync_directory'](root)

    clean_detached(detached)


def cleanup_only(root):

    """Clean verified terminal records.

    Caller must hold the lifecycle lock throughout.
    Never restore live configuration.
    """

    root = safe_root(root)

    plan = recovery_plan(root)

    require(
        plan["status"] in {
            "clean",
            "cleanup-required",
        },
        "Active or unsafe recovery record exists",
    )

    cleaned = []

    for name in plan["cleanup"]:

        path = root / name

        if name.startswith(ACTIVE_PREFIX):
            cleanup_terminal_record(path)
        else:
            clean_detached(path)

        cleaned.append(name)

    return {
        "status": "clean",
        "cleaned": cleaned,
    }


def main():

    parser = argparse.ArgumentParser(
        description=(
            "Inspect durable configuration recovery records"
        )
    )

    parser.add_argument(
        "operation",
        choices=("inspect",),
    )

    arguments = parser.parse_args()

    root = os.environ.get("TRIM_PKGVAR")

    require(
        bool(root),
        "Missing application data directory",
    )

    result = preview(
        Path(root)
    )

    print(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
    )

    return (
        3
        if result["status"] == "blocked"
        else 0
    )


if __name__ == "__main__":

    try:

        sys.exit(main())

    except (
        RecoveryError,
        JournalError,
        OSError,
        ValueError,
    ) as exc:

        print(
            json.dumps({
                "status": "blocked",
                "reason": type(exc).__name__,
            })
        )

        sys.exit(1)
