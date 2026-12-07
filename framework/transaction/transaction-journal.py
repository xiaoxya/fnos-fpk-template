#!/usr/bin/env python3

"""Durable transaction metadata and snapshot validation.

All mutation operations require the caller to continuously
hold the application lifecycle lock.

This module never starts or stops services, restores live
configuration, or acquires the lifecycle lock itself.
"""

import copy
import hashlib
import json
import os
import re
import stat
import tempfile
import time

from pathlib import Path


VERSION = 1

MAX_JOURNAL = 65536

MAX_SNAPSHOT = 8 * 1024 * 1024

JOURNAL_NAME = "journal.json"

DIRECTORY_PATTERN = re.compile(
    r"\.config-transaction-[A-Za-z0-9_-]{1,128}"
)

HASH_PATTERN = re.compile(
    r"[0-9a-f]{64}"
)

KINDS = {
    "write-only",
    "gateway-only",
    "full",
}

FILES = {
    "settings.json",
    "gateway.json",
}

TERMINAL = {
    "committed",
    "rolled_back",
}

TRANSITIONS = {
    "prepared": {
        "stopping",
        "writing",
        "rolling_back",
    },
    "stopping": {
        "writing",
        "rolling_back",
    },
    "writing": {
        "starting",
        "verifying",
        "rolling_back",
    },
    "starting": {
        "verifying",
        "rolling_back",
    },
    "verifying": {
        "committed",
        "rolling_back",
    },
    "rolling_back": {
        "rolled_back",
    },
    "committed": set(),
    "rolled_back": set(),
}

ROOT_FIELDS = {
    "schema_version",
    "transaction_id",
    "transaction",
    "phase",
    "sequence",
    "created_ns",
    "updated_ns",
    "core_was_running",
    "gateway_was_running",
    "expected_files",
    "snapshots",
}


class JournalError(RuntimeError):
    """Safe durable journal error."""


def require(condition, message):

    if not condition:

        raise JournalError(message)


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



def safe_directory(path, private=False):

    path = Path(path)

    info = path.lstat()

    require(
        stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.geteuid(),
        "Unsafe transaction directory",
    )

    if private:

        require(
            info.st_mode & 0o777 == 0o700,
            "Transaction directory must use mode 0700",
        )

    else:

        require(
            fnos_root_permissions(path, info),
            "Unsafe application data permissions",
        )

    return path


def fsync_directory(path):

    descriptor = os.open(
        path,
        os.O_RDONLY
        | os.O_DIRECTORY
        | os.O_NOFOLLOW
        | os.O_CLOEXEC,
    )

    try:

        os.fsync(descriptor)

    finally:

        os.close(descriptor)


def read_private_file(path, limit):

    descriptor = os.open(
        path,
        os.O_RDONLY
        | os.O_NOFOLLOW
        | os.O_NONBLOCK
        | os.O_CLOEXEC,
    )

    try:

        info = os.fstat(descriptor)

        require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.geteuid()
            and info.st_nlink == 1
            and info.st_mode & 0o777 == 0o600,
            "Unsafe journal or snapshot file",
        )

        require(
            0 <= info.st_size <= limit,
            "Journal or snapshot exceeds size limit",
        )

        result = bytearray()

        while len(result) <= limit:

            chunk = os.read(
                descriptor,
                min(
                    65536,
                    limit + 1 - len(result),
                ),
            )

            if not chunk:

                break

            result.extend(chunk)

        require(
            len(result) <= limit,
            "Journal or snapshot exceeds size limit",
        )

        require(
            len(result) == info.st_size,
            "File changed during journal read",
        )

        after = os.fstat(descriptor)

        require(
            (
                info.st_size,
                info.st_mtime_ns,
                info.st_ctime_ns,
            )
            == (
                after.st_size,
                after.st_mtime_ns,
                after.st_ctime_ns,
            ),
            "File changed during journal read",
        )

        return bytes(result)

    finally:

        os.close(descriptor)


def digest(data):

    return hashlib.sha256(data).hexdigest()


def strict_json(data):

    require(
        type(data) is bytes
        and len(data) <= MAX_JOURNAL,
        "Invalid journal document size",
    )

    def unique_pairs(pairs):

        result = {}

        for name, value in pairs:

            require(
                name not in result,
                "Duplicate journal property",
            )

            result[name] = value

        return result

    def reject_constant(value):

        raise JournalError(
            "Invalid journal constant"
        )

    try:

        document = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=unique_pairs,
            parse_constant=reject_constant,
        )

    except (
        UnicodeError,
        ValueError,
        RecursionError,
    ):

        raise JournalError(
            "Invalid journal JSON"
        ) from None

    require(
        type(document) is dict,
        "Invalid journal root",
    )

    return document


def validate_snapshot(name, record):

    require(
        name in FILES
        and type(record) is dict,
        "Invalid snapshot record",
    )

    require(
        set(record) == {
            "exists",
            "filename",
            "size",
            "sha256",
        },
        "Invalid snapshot fields",
    )

    require(
        type(record["exists"]) is bool,
        "Invalid snapshot existence flag",
    )

    if not record["exists"]:

        require(
            name != "settings.json",
            "Core settings cannot be absent",
        )

        require(
            record["filename"] is None
            and record["sha256"] is None
            and type(record["size"]) is int
            and record["size"] == 0,
            "Invalid absent snapshot record",
        )

        return

    require(
        record["filename"] == name,
        "Snapshot filename mismatch",
    )

    require(
        type(record["size"]) is int
        and 0 < record["size"] <= MAX_SNAPSHOT,
        "Invalid snapshot size",
    )

    require(
        type(record["sha256"]) is str
        and HASH_PATTERN.fullmatch(
            record["sha256"]
        ),
        "Invalid snapshot hash",
    )


def validate_document(document, directory):

    require(
        type(document) is dict
        and set(document) in (
            ROOT_FIELDS,
            ROOT_FIELDS | {"rollback_from"},
        ),
        "Invalid journal fields",
    )

    require(
        type(document["schema_version"]) is int
        and document["schema_version"] == VERSION,
        "Unsupported journal schema",
    )

    name = Path(directory).name

    require(
        DIRECTORY_PATTERN.fullmatch(name)
        and document["transaction_id"] == name,
        "Journal transaction identity mismatch",
    )

    kind = document["transaction"]

    phase = document["phase"]

    require(
        type(kind) is str
        and kind in KINDS,
        "Invalid transaction type",
    )

    require(
        type(phase) is str
        and phase in TRANSITIONS,
        "Invalid journal phase",
    )

    require(
        type(document["sequence"]) is int
        and 0 <= document["sequence"] <= 1000000,
        "Invalid journal sequence",
    )

    for key in (
        "created_ns",
        "updated_ns",
    ):

        require(
            type(document[key]) is int
            and document[key] > 0,
            "Invalid journal timestamp",
        )

    require(
        document["updated_ns"]
        >= document["created_ns"],
        "Invalid journal timestamp ordering",
    )

    for key in (
        "core_was_running",
        "gateway_was_running",
    ):

        require(
            type(document[key]) is bool,
            "Invalid service state",
        )

    expected = document["expected_files"]

    require(
        type(expected) is list
        and all(
            type(name) is str
            and name in FILES
            for name in expected
        ),
        "Invalid expected snapshot files",
    )

    require(
        expected == sorted(set(expected)),
        "Duplicate or unsorted snapshot files",
    )

    if kind == "full":

        require(
            "settings.json" in expected,
            "Full transaction requires Core snapshot",
        )

    else:

        require(
            expected == ["gateway.json"],
            "Invalid Gateway transaction snapshot scope",
        )

    snapshots = document["snapshots"]

    require(
        type(snapshots) is dict
        and set(snapshots).issubset(expected),
        "Unexpected snapshot scope",
    )

    for name, record in snapshots.items():

        validate_snapshot(name, record)

    rollback_from = document.get("rollback_from")

    if rollback_from is not None:

        require(
            type(rollback_from) is str
            and rollback_from in {
                "prepared",
                "stopping",
                "writing",
                "starting",
                "verifying",
            },
            "Invalid rollback source phase",
        )

        require(
            phase in {"rolling_back", "rolled_back"},
            "Unexpected rollback source phase",
        )

    if phase in {
        "writing",
        "starting",
        "verifying",
        "committed",
    } or rollback_from in {
        "writing",
        "starting",
        "verifying",
    }:

        require(
            set(snapshots) == set(expected),
            "Required snapshots incomplete",
        )

    return document


def atomic_write(directory, document):

    directory = safe_directory(
        directory,
        private=True,
    )

    validate_document(
        document,
        directory,
    )

    payload = (
        json.dumps(
            document,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
            indent=2,
        ) + "\n"
    ).encode("utf-8")

    require(
        len(payload) <= MAX_JOURNAL,
        "Journal document too large",
    )

    target = directory / JOURNAL_NAME

    if target.exists() or target.is_symlink():

        read_private_file(
            target,
            MAX_JOURNAL,
        )

    descriptor, filename = tempfile.mkstemp(
        prefix=".journal-",
        suffix=".tmp",
        dir=directory,
    )

    temporary = Path(filename)

    try:

        with os.fdopen(
            descriptor,
            "wb",
        ) as stream:

            os.fchmod(
                stream.fileno(),
                0o600,
            )

            stream.write(payload)
            stream.flush()

            os.fsync(
                stream.fileno()
            )

        os.replace(
            temporary,
            target,
        )

        fsync_directory(directory)

    finally:

        temporary.unlink(
            missing_ok=True
        )


class Journal:

    def __init__(
        self,
        directory,
        document,
    ):

        self.directory = safe_directory(
            directory,
            private=True,
        )

        self.document = copy.deepcopy(
            validate_document(
                document,
                self.directory,
            )
        )

    @classmethod
    def create(
        cls,
        directory,
        kind,
        core_running,
        gateway_running,
        expected_files,
    ):

        directory = safe_directory(
            directory,
            private=True,
        )

        safe_directory(
            directory.parent
        )

        require(
            DIRECTORY_PATTERN.fullmatch(
                directory.name
            ),
            "Invalid transaction directory name",
        )

        require(
            not list(directory.iterdir()),
            "New transaction directory is not empty",
        )

        stamp = time.time_ns()

        document = {
            "schema_version": VERSION,
            "transaction_id": directory.name,
            "transaction": kind,
            "phase": "prepared",
            "sequence": 0,
            "created_ns": stamp,
            "updated_ns": stamp,
            "core_was_running": core_running,
            "gateway_was_running": gateway_running,
            "expected_files": sorted(
                expected_files
            ),
            "snapshots": {},
        }

        journal = cls(
            directory,
            document,
        )

        atomic_write(
            directory,
            document,
        )

        # Persist the directory entry before
        # any external service operation.

        fsync_directory(
            directory.parent
        )

        return journal

    @classmethod
    def open(cls, directory):

        directory = safe_directory(
            directory,
            private=True,
        )

        safe_directory(
            directory.parent
        )

        document = strict_json(
            read_private_file(
                directory / JOURNAL_NAME,
                MAX_JOURNAL,
            )
        )

        return cls(
            directory,
            document,
        )

    @property
    def phase(self):

        return self.document["phase"]

    def state(self):

        return copy.deepcopy(
            self.document
        )

    def persist(self, updated):

        current = strict_json(
            read_private_file(
                self.directory / JOURNAL_NAME,
                MAX_JOURNAL,
            )
        )

        require(
            current == self.document,
            "Stale transaction journal instance",
        )

        updated["sequence"] = (
            self.document["sequence"] + 1
        )

        updated["updated_ns"] = max(
            time.time_ns(),
            self.document["updated_ns"],
        )

        validate_document(
            updated,
            self.directory,
        )

        atomic_write(
            self.directory,
            updated,
        )

        self.document = copy.deepcopy(
            updated
        )

    def record_snapshot(
        self,
        name,
        exists=True,
    ):

        require(
            self.phase in {
                "prepared",
                "stopping",
            },
            "Snapshot registration is closed",
        )

        require(
            name in self.document[
                "expected_files"
            ],
            "Unexpected snapshot name",
        )

        require(
            name not in self.document[
                "snapshots"
            ],
            "Snapshot is already registered",
        )

        require(
            type(exists) is bool,
            "Invalid snapshot existence flag",
        )

        path = self.directory / name

        if exists:

            content = read_private_file(
                path,
                MAX_SNAPSHOT,
            )

            # The existing transaction engine
            # creates the snapshot. Ensure both
            # its contents and entry are durable.

            descriptor = os.open(
                path,
                os.O_RDONLY
                | os.O_NOFOLLOW
                | os.O_CLOEXEC,
            )

            try:

                os.fsync(descriptor)

            finally:

                os.close(descriptor)

            fsync_directory(
                self.directory
            )

            record = {
                "exists": True,
                "filename": name,
                "size": len(content),
                "sha256": digest(content),
            }

        else:

            require(
                not path.exists()
                and not path.is_symlink(),
                "Absent snapshot unexpectedly exists",
            )

            record = {
                "exists": False,
                "filename": None,
                "size": 0,
                "sha256": None,
            }

        updated = self.state()

        updated["snapshots"][name] = record

        self.persist(updated)

    def verify_snapshots(
        self,
        require_complete=False,
    ):

        snapshots = self.document[
            "snapshots"
        ]

        if require_complete:

            require(
                set(snapshots)
                == set(
                    self.document[
                        "expected_files"
                    ]
                ),
                "Required snapshots incomplete",
            )

        result = {}

        for name, record in snapshots.items():

            path = self.directory / name

            if not record["exists"]:

                require(
                    not path.exists()
                    and not path.is_symlink(),
                    "Unexpected absent snapshot file",
                )

                result[name] = None
                continue

            data = read_private_file(
                path,
                MAX_SNAPSHOT,
            )

            require(
                len(data) == record["size"]
                and digest(data)
                == record["sha256"],
                "Snapshot integrity verification failed",
            )

            result[name] = path

        return result

    def transition(self, phase):

        require(
            type(phase) is str
            and phase in TRANSITIONS[
                self.phase
            ],
            "Invalid transaction phase transition",
        )

        if phase in {
            "writing",
            "starting",
            "verifying",
            "committed",
        }:

            self.verify_snapshots(
                require_complete=True,
            )

        elif phase == "rolling_back":

            self.verify_snapshots()

        updated = self.state()

        if phase == "rolling_back":

            updated["rollback_from"] = self.phase

        updated["phase"] = phase

        self.persist(updated)

    def recovery_decision(self):

        if self.phase in TERMINAL:

            return "cleanup-only"

        self.verify_snapshots(
            require_complete=(
                self.phase in {
                    "writing",
                    "starting",
                    "verifying",
                }
            )
        )

        return "recovery-required"


def inspect_pending(root):

    root = safe_directory(root)

    entries = []

    for directory in sorted(
        root.glob(".config-transaction-*")
    ):

        entry = {
            "transaction_id": directory.name,
            "phase": None,
            "decision": "manual-review",
        }

        try:

            journal = Journal.open(
                directory
            )

            entry["phase"] = journal.phase

            entry["decision"] = (
                journal.recovery_decision()
            )

        except (
            JournalError,
            OSError,
            ValueError,
            TypeError,
        ):

            # Legacy, incomplete, unsafe or
            # corrupted records are never
            # automatically classified as safe.

            pass

        entries.append(entry)

    return entries


def recovery_required(root):

    entries = inspect_pending(root)

    return any(
        item["decision"] != "cleanup-only"
        for item in entries
    )


def cleanup_terminal(directory):

    """Compatibility entry for terminal cleanup.

    Delegate to the shared recovery cleanup engine.
    Caller must retain lifecycle operation ownership.
    """

    import runpy

    from pathlib import Path

    recovery = runpy.run_path(
        str(
            Path(__file__).resolve().parent
            / "transaction-recovery.py"
        )
    )

    try:
        return recovery[
            "cleanup_terminal_record"
        ](directory)

    except (
        recovery["RecoveryError"],
        recovery["JournalError"],
    ) as exc:

        # runpy creates independent exception classes.
        # Preserve this module's public JournalError
        # contract for existing transaction callers.

        message = str(exc)

        if message == "Active transaction cannot be cleaned":
            message = "Cannot clean an active transaction"

        raise JournalError(message) from exc


def assert_no_pending(root):

    """Fail closed until recovery is explicitly resolved."""

    entries = inspect_pending(root)

    require(
        not entries,
        "Unresolved transaction recovery record exists",
    )
