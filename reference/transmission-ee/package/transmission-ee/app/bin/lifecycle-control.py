#!/usr/bin/env python3

"""Native application lifecycle coordinator.

Reuse the authorized transaction lifecycle lock.

This module does not acquire locks inside existing
Core or Gateway service controllers.
"""

import os
import runpy
import stat
import subprocess
import sys
import tempfile
import time

from pathlib import Path


BASE = Path(__file__).resolve().parent

HOST_PATH = "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

OPERATIONS = {
    "status",
    "start",
    "stop",
    "restart",
    "configure-legacy",
    "install",
    "upgrade-prepare",
    "upgrade-finish",
}


# Operations that must not proceed while a persistent
# configuration transaction remains unresolved.
#
# Status stays read-only. Stop remains available for
# emergency shutdown, without performing recovery.

RECOVERY_GATED_OPERATIONS = frozenset({
    "start",
    "restart",
    "configure-legacy",
    "install",
    "upgrade-prepare",
    "upgrade-finish",
})


class LifecycleError(ValueError):

    def __init__(self, message, exit_code=1):

        super().__init__(message)

        self.exit_code = exit_code


class LifecycleCommandError(LifecycleError):
    """Preserve the exit code of a failed child command."""

    def __init__(self, command, returncode):

        code = (
            128 - returncode
            if returncode < 0
            else returncode
        )

        if not 1 <= code <= 255:

            code = 1

        super().__init__(
            "Lifecycle command failed: "
            + Path(command).name
            + f" (exit {returncode})",
            exit_code=code,
        )


def require(condition, message):

    if not condition:

        raise LifecycleError(message)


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



def runtime_paths(source, base=BASE):

    try:

        app = Path(
            source["TRIM_APPDEST"]
        ).resolve(strict=True)

        root = Path(
            source["TRIM_PKGVAR"]
        ).resolve(strict=True)

    except (KeyError, OSError, ValueError):

        raise LifecycleError(
            "Invalid platform runtime paths"
        ) from None

    require(
        app.is_dir()
        and root.is_dir()
        and app != root
        and app / "bin" == Path(base).resolve(),
        "Invalid application runtime directories",
    )

    info = root.stat()

    require(
        info.st_uid == os.geteuid()
        and fnos_root_permissions(root, info),
        "Unsafe application data directory",
    )

    return app, root


def clean_environment(source, app, root):

    # Preserve native installation/configuration
    # wizard fields for legacy compatibility.

    result = dict(source)

    result.pop("FNOS_MUTATION_LOCK_FD", None)

    for name in (
        "LD_LIBRARY_PATH",
        "LD_PRELOAD",
        "LD_AUDIT",
        "PYTHONPATH",
        "PYTHONHOME",
        "BASH_ENV",
        "ENV",
        "SHELLOPTS",
        "BASHOPTS",
    ):

        result.pop(name, None)

    for name in tuple(result):

        if name.startswith("BASH_FUNC_"):

            result.pop(name, None)

    result.update({
        "PATH": HOST_PATH,
        "TRIM_APPDEST": str(app),
        "TRIM_PKGVAR": str(root),
        "PYTHONNOUSERSITE": "1",
    })

    return result


class Lifecycle:

    def __init__(
        self,
        app,
        root,
        environment,
        lock_factory,
        runner=None,
    ):

        self.app = Path(app)
        self.root = Path(root)

        self.bin = self.app / "bin"

        self.environment = dict(environment)

        self.environment.pop(
            "FNOS_MUTATION_LOCK_FD",
            None,
        )

        self.mutation_lock_fd = None

        self.lock_factory = lock_factory

        self.runner = (
            subprocess.run
            if runner is None
            else runner
        )

    def run(self, arguments, accepted=(0,)):

        environment = dict(self.environment)

        environment.pop(
            "FNOS_MUTATION_LOCK_FD",
            None,
        )

        options = {
            "env": environment,
            "cwd": str(self.app),
            "close_fds": True,
            "check": False,
        }

        if self.mutation_lock_fd is not None:

            mutation = runpy.run_path(
                str(BASE / "mutation-process.py")
            )

            descriptor = self.mutation_lock_fd

            options["env"] = mutation[
                "mutation_environment"
            ](
                self.root.resolve(),
                descriptor,
                environment,
            )

            options["pass_fds"] = (
                descriptor,
            )

        result = self.runner(
            [str(item) for item in arguments],
            **options,
        )

        if result.returncode not in accepted:

            raise LifecycleCommandError(
                arguments[0],
                result.returncode,
            )

        return result.returncode

    def python(self, name, *arguments):

        return self.run([
            sys.executable,
            "-I",
            self.bin / name,
            *arguments,
        ])

    def service(self, action):

        return self.run(
            [
                self.bin / "service-control",
                action,
            ],
            accepted=(
                (0, 3)
                if action == "status"
                else (0,)
            ),
        )

    def backup_config(self):

        config = self.root / "config"

        if not config.exists():

            return None

        require(
            not config.is_symlink()
            and config.is_dir(),
            "Invalid configuration directory",
        )

        backups = self.root / "backups"

        backups.mkdir(
            mode=0o700,
            exist_ok=True,
        )

        info = backups.lstat()

        require(
            stat.S_ISDIR(info.st_mode)
            and info.st_uid == os.geteuid()
            and not info.st_mode & 0o022,
            "Unsafe backup directory",
        )

        backups.chmod(0o700)

        stamp = time.strftime(
            "%Y%m%d-%H%M%S"
        )

        fd, name = tempfile.mkstemp(
            prefix=f".pre-upgrade-{stamp}-",
            suffix=".tmp",
            dir=backups,
        )

        temporary = Path(name)

        os.close(fd)

        destination = backups / (
            temporary.name.removeprefix(".")
            .removesuffix(".tmp")
            + ".tar.gz"
        )

        try:

            self.run([
                "/usr/bin/tar",
                "-czf",
                temporary,
                "-C",
                self.root,
                "config",
            ])

            temporary.chmod(0o600)

            with temporary.open("rb") as stream:

                os.fsync(stream.fileno())

            require(
                not destination.exists()
                and not destination.is_symlink(),
                "Upgrade backup already exists",
            )

            os.link(
                temporary,
                destination,
            )

            temporary.unlink()

            directory = os.open(
                backups,
                os.O_RDONLY
                | os.O_DIRECTORY
                | os.O_CLOEXEC,
            )

            try:

                os.fsync(directory)

            finally:

                os.close(directory)

            print(
                "[OK] Upgrade configuration backup:",
                destination.name,
            )

            return destination

        finally:

            temporary.unlink(
                missing_ok=True
            )

    def require_recovery_clear(self, operation):

        """Fail closed when persistent recovery is pending.

        This gate is deliberately read-only.
        It does not restore configurations, clean records,
        or claim that orphaned processes are quiescent.
        """

        if operation not in RECOVERY_GATED_OPERATIONS:
            return

        recovery = runpy.run_path(
            str(BASE / "transaction-recovery.py")
        )

        plan = recovery["recovery_plan"](self.root)

        status = plan.get("status")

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

        raise LifecycleError(
            messages.get(
                status,
                "Unknown transaction recovery state",
            )
            + "; lifecycle operation refused"
        )

    def execute_locked(self, operation):

        self.require_recovery_clear(operation)

        if operation in (
            "start",
            "stop",
            "restart",
        ):

            return self.service(operation)

        if operation == "configure-legacy":

            # This launcher does not acquire its own
            # lifecycle lock. The coordinator owns it.

            return self.run([
                self.bin / "config-transaction",
            ])

        if operation == "install":

            self.python(
                "gateway-wizard.py",
                "validate-install",
            )

            self.python(
                "manage-config.py",
                "install",
            )

            return self.python(
                "gateway-wizard.py",
                "install",
            )

        if operation == "upgrade-prepare":

            # Hold one continuous lock across
            # service stop and configuration backup.

            self.service("stop")

            self.backup_config()

            return 0

        if operation == "upgrade-finish":

            settings = (
                self.root
                / "config/settings.json"
            )

            require(
                settings.is_file(),
                "Transmission settings missing",
            )

            return self.python(
                "backup-manager.py"
            )

        raise LifecycleError(
            "Unsupported lifecycle operation"
        )

    def execute(self, operation):

        require(
            operation in OPERATIONS,
            "Unsupported lifecycle operation",
        )

        # Keep application-center status probes
        # lightweight and compatible with fnOS.

        if operation == "status":

            return self.service("status")

        # Do not invoke authorized Worker from here.
        # Worker owns the same lock independently.

        require(
            self.mutation_lock_fd is None,
            "Nested lifecycle execution rejected",
        )

        with self.lock_factory(self.root) as descriptor:

            if descriptor is not None:

                mutation = runpy.run_path(
                    str(BASE / "mutation-process.py")
                )

                mutation["mutation_environment"](
                    self.root.resolve(),
                    descriptor,
                    {},
                )

            self.mutation_lock_fd = descriptor

            try:

                return self.execute_locked(
                    operation
                )

            finally:

                self.mutation_lock_fd = None


def main():

    require(
        len(sys.argv) == 2
        and sys.argv[1] in OPERATIONS,
        "Invalid lifecycle operation",
    )

    os.umask(0o077)

    source = dict(os.environ)

    app, root = runtime_paths(source)

    environment = clean_environment(
        source,
        app,
        root,
    )

    coordinator = runpy.run_path(
        str(
            BASE
            / "config-authorized-transaction.py"
        )
    )

    controller = Lifecycle(
        app,
        root,
        environment,
        coordinator["lifecycle_lock"],
    )

    return controller.execute(
        sys.argv[1]
    )


if __name__ == "__main__":

    try:

        sys.exit(main())

    except LifecycleError as exc:

        print(
            "[FAIL] Lifecycle operation:",
            str(exc),
            file=sys.stderr,
        )

        sys.exit(exc.exit_code)

    except (
        OSError,
        ValueError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as exc:

        print(
            "[FAIL] Lifecycle operation:",
            str(exc),
            file=sys.stderr,
        )

        sys.exit(1)
