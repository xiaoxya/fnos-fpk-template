#!/usr/bin/env python3

"""Single-use confirmation for ordinary configuration changes.

This module does not execute transactions or control services.

The caller must acquire the application lifecycle lock
before verifying current configuration state and consuming
a confirmation for an actual configuration transaction.
"""

import contextlib
import fcntl
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import stat
import tempfile
import time

from pathlib import Path


TTL_SECONDS = 600
MAX_RECORD_SIZE = 4096

TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{43}$")
DIGEST_PATTERN = re.compile(r"^[a-f0-9]{64}$")


class ConfirmationError(ValueError):
    """Safe confirmation error."""


def sha256(data):

    return hashlib.sha256(data).hexdigest()


def valid_digest(value):

    return (
        isinstance(value, str)
        and DIGEST_PATTERN.fullmatch(value) is not None
    )


def request_digest(request):

    """Hash a normalized ordinary configuration request."""

    if not isinstance(request, dict):

        raise ConfirmationError(
            "Invalid configuration request"
        )

    for key, value in request.items():

        if not isinstance(key, str):

            raise ConfirmationError(
                "Invalid configuration field"
            )

        if not isinstance(value, str):

            raise ConfirmationError(
                "Invalid configuration value"
            )

        if any(
            term in key.lower()
            for term in (
                "password",
                "username",
                "credential",
                "secret",
                "token",
            )
        ):

            raise ConfirmationError(
                "Credential fields are not supported"
            )

    encoded = json.dumps(
        request,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    return sha256(encoded)


def configuration_digest(root):

    """Bind authorization to existing persistent settings."""

    root = Path(root)

    result = {}

    for name in (
        "settings.json",
        "gateway.json",
    ):

        path = root / "config" / name

        if path.is_symlink():

            raise ConfirmationError(
                "Unsafe configuration path"
            )

        if not path.exists():

            result[name] = None
            continue

        if not path.is_file():

            raise ConfirmationError(
                "Invalid configuration file"
            )

        result[name] = sha256(
            path.read_bytes()
        )

    if result["settings.json"] is None:

        raise ConfirmationError(
            "Transmission settings missing"
        )

    return sha256(
        json.dumps(
            result,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    )


class ConfirmationStore:

    def __init__(self, root, clock=None):

        self.root = Path(root).resolve()

        if not self.root.is_dir():

            raise ConfirmationError(
                "Application data directory missing"
            )

        self.directory = (
            self.root / ".config-confirmation"
        )

        self.record = self.directory / "pending.json"
        self.lockfile = self.directory / "confirmation.lock"

        self.clock = (
            clock if clock is not None else time.time
        )

    def now(self):

        value = float(self.clock())

        if not math.isfinite(value) or value < 0:

            raise ConfirmationError(
                "Invalid system time"
            )

        return value

    def ensure_directory(self):

        try:

            self.directory.mkdir(mode=0o700)

        except FileExistsError:

            pass

        info = self.directory.lstat()

        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o700
        ):

            raise ConfirmationError(
                "Unsafe confirmation directory"
            )

    @staticmethod
    def validate_file(info):

        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_nlink != 1
            or stat.S_IMODE(info.st_mode) != 0o600
        ):

            raise ConfirmationError(
                "Unsafe confirmation file"
            )

    @contextlib.contextmanager
    def lock(self):

        self.ensure_directory()

        fd = os.open(
            self.lockfile,
            os.O_CREAT
            | os.O_RDWR
            | os.O_NOFOLLOW
            | os.O_NONBLOCK
            | os.O_CLOEXEC,
            0o600,
        )

        try:

            self.validate_file(
                os.fstat(fd)
            )

            fcntl.flock(
                fd,
                fcntl.LOCK_EX,
            )

            yield

        finally:

            os.close(fd)

    def sync_directory(self):

        fd = os.open(
            self.directory,
            os.O_RDONLY
            | os.O_DIRECTORY
            | os.O_NOFOLLOW,
        )

        try:

            os.fsync(fd)

        finally:

            os.close(fd)

    def read_record(self):

        try:

            fd = os.open(
                self.record,
                os.O_RDONLY
                | os.O_NOFOLLOW
                | os.O_NONBLOCK
                | os.O_CLOEXEC,
            )

        except FileNotFoundError:

            return None

        with os.fdopen(fd, "rb") as file:

            self.validate_file(
                os.fstat(file.fileno())
            )

            raw = file.read(MAX_RECORD_SIZE + 1)

        if len(raw) > MAX_RECORD_SIZE:

            raise ConfirmationError(
                "Invalid confirmation record"
            )

        try:

            record = json.loads(raw)

        except (ValueError, UnicodeError):

            raise ConfirmationError(
                "Invalid confirmation record"
            ) from None

        required = {
            "version",
            "token_digest",
            "request_digest",
            "state_digest",
            "issued_at",
            "expires_at",
        }

        if (
            not isinstance(record, dict)
            or set(record) != required
            or type(record["version"]) is not int
            or record["version"] != 1
        ):

            raise ConfirmationError(
                "Invalid confirmation record"
            )

        for name in (
            "token_digest",
            "request_digest",
            "state_digest",
        ):

            if not valid_digest(record[name]):

                raise ConfirmationError(
                    "Invalid confirmation digest"
                )

        issued = record["issued_at"]
        expires = record["expires_at"]

        if (
            type(issued) not in (int, float)
            or type(expires) not in (int, float)
            or not math.isfinite(issued)
            or not math.isfinite(expires)
            or issued < 0
            or expires != issued + TTL_SECONDS
        ):

            raise ConfirmationError(
                "Invalid confirmation lifetime"
            )

        return record

    def write_record(self, record):

        fd, name = tempfile.mkstemp(
            prefix=".pending-",
            dir=self.directory,
        )

        temporary = Path(name)

        try:

            with os.fdopen(fd, "w") as output:

                os.fchmod(output.fileno(), 0o600)

                json.dump(
                    record,
                    output,
                    sort_keys=True,
                    separators=(",", ":"),
                )

                output.flush()

                os.fsync(output.fileno())

            os.replace(
                temporary,
                self.record,
            )

            self.sync_directory()

        finally:

            temporary.unlink(missing_ok=True)

    def remove_record(self):

        self.record.unlink(missing_ok=True)

        self.sync_directory()

    def issue(self, request, state):

        """Issue a new token, invalidating any previous token."""

        if not valid_digest(request):

            raise ConfirmationError(
                "Invalid request digest"
            )

        if not valid_digest(state):

            raise ConfirmationError(
                "Invalid state digest"
            )

        with self.lock():

            # Reject unsafe or malformed existing state.

            self.read_record()

            token = secrets.token_urlsafe(32)

            now = self.now()

            record = {
                "version": 1,
                "token_digest": sha256(
                    token.encode("ascii")
                ),
                "request_digest": request,
                "state_digest": state,
                "issued_at": now,
                "expires_at": now + TTL_SECONDS,
            }

            self.write_record(record)

        return token

    def consume(self, token, request, state):

        """Validate and consume a token exactly once."""

        if (
            not isinstance(token, str)
            or TOKEN_PATTERN.fullmatch(token) is None
        ):

            raise ConfirmationError(
                "Invalid confirmation token"
            )

        if (
            not valid_digest(request)
            or not valid_digest(state)
        ):

            raise ConfirmationError(
                "Invalid confirmation context"
            )

        with self.lock():

            record = self.read_record()

            if record is None:

                raise ConfirmationError(
                    "Confirmation unavailable"
                )

            now = self.now()

            if (
                now < record["issued_at"]
                or now >= record["expires_at"]
            ):

                self.remove_record()

                raise ConfirmationError(
                    "Confirmation expired"
                )

            token_hash = sha256(
                token.encode("ascii")
            )

            if not hmac.compare_digest(
                token_hash,
                record["token_digest"],
            ):

                raise ConfirmationError(
                    "Confirmation rejected"
                )

            if not hmac.compare_digest(
                request,
                record["request_digest"],
            ):

                self.remove_record()

                raise ConfirmationError(
                    "Configuration request changed"
                )

            if not hmac.compare_digest(
                state,
                record["state_digest"],
            ):

                self.remove_record()

                raise ConfirmationError(
                    "Configuration state changed"
                )

            # Consume before the caller executes a transaction.
            # A failed transaction requires fresh confirmation.

            self.remove_record()

            return True
