#!/usr/bin/env python3

import json
import copy
import os
import runpy
import shutil
import subprocess
import sys
import tempfile

from pathlib import Path

os.umask(0o077)

BASE = Path(__file__).resolve().parent


class TransactionError(RuntimeError):
    pass


class JournalPersistenceError(TransactionError):
    """Durability is uncertain; retain recovery state."""


class Transaction:

    def __init__(self, root, base=BASE):

        self.root = Path(root)
        self.base = Path(base)

        self.config = self.root / "config"

        self.settings = (
            self.config / "settings.json"
        )

        self.gateway = (
            self.config / "gateway.json"
        )

        self.core = self.base / "service-control"

        self.proxy = self.base / "gateway-control"

        self.manager = (
            self.base / "manage-config.py"
        )

        self.planner = runpy.run_path(
            str(self.base / "config-planner.py")
        )

        self.gateway_manager = (
            self.planner["gateway"]
        )

        self.backup = None
        self.snapshots = {}

        self.journal = None

        self.mutation_lock_fd = None

        self.mutation_module = runpy.run_path(
            str(BASE / "mutation-process.py")
        )

        self.journal_module = runpy.run_path(
            str(BASE / "transaction-journal.py")
        )

    def bind_mutation_lock(self, descriptor):

        """Bind the caller-owned lifecycle lock.

        This object does not own or close the descriptor.
        The caller must retain it for the complete operation.
        """

        environment = self.mutation_module[
            "mutation_environment"
        ](
            self.root.resolve(),
            descriptor,
            {},
        )

        if environment.get(
            "FNOS_MUTATION_LOCK_FD"
        ) != str(descriptor):

            raise TransactionError(
                "Mutation lock validation failed"
            )

        self.mutation_lock_fd = descriptor

    def run(self, command, capture=False):

        arguments = [
            str(item) for item in command
        ]

        environment = dict(os.environ)

        # Never allow an ambient descriptor to activate
        # the controlled service launch path.

        environment.pop(
            "FNOS_MUTATION_LOCK_FD",
            None,
        )

        options = {
            "stdout": (
                subprocess.PIPE
                if capture else None
            ),
            "text": True,
            "timeout": 180,
            "env": environment,
            "close_fds": True,
        }

        if self.mutation_lock_fd is not None:

            descriptor = self.mutation_lock_fd

            options["env"] = self.mutation_module[
                "mutation_environment"
            ](
                self.root.resolve(),
                descriptor,
                environment,
            )

            options["pass_fds"] = (
                descriptor,
            )

        try:

            result = subprocess.run(
                arguments,
                **options,
            )

        except subprocess.TimeoutExpired:

            if self.mutation_lock_fd is not None:

                # subprocess.run terminates its immediate
                # child on timeout, but descendants may
                # survive. Do not enter ordinary rollback
                # while their state remains uncertain.

                raise JournalPersistenceError(
                    "Mutation process timed out; "
                    "recovery state retained"
                ) from None

            raise

        if result.returncode != 0:

            raise TransactionError(
                "Command failed: "
                + Path(command[0]).name
                + f" (exit {result.returncode})"
            )

        return result.stdout

    def running(self, command):

        result = subprocess.run(
            [str(item) for item in command],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
            env={
                key: value
                for key, value in os.environ.items()
                if key != "FNOS_MUTATION_LOCK_FD"
            },
            close_fds=True,
        )

        if result.returncode == 0:
            return True

        if result.returncode == 3:
            return False

        raise TransactionError(
            "Unable to determine service state"
        )

    def core_running(self):

        return self.running(
            [self.core, "core-status"]
        )

    def gateway_running(self):

        return self.running(
            [self.proxy, "status"]
        )

    def check_gateway(self, target):

        if not self.gateway_running():

            raise TransactionError(
                "Gateway health check failed"
            )

        socket = (
            Path(os.environ["TRIM_APPDEST"])
            / "transmission-gateway.sock"
        )

        output = self.run(
            [
                "/usr/bin/env",
                "-u", "LD_LIBRARY_PATH",
                "-u", "LD_PRELOAD",
                "/usr/bin/curl",
                "--unix-socket", socket,
                "--max-time", "5",
                "-fsS",
                "http://localhost/app/"
                "transmission-ee/health",
            ],
            capture=True,
        )

        health = json.loads(output)

        if health.get("status") != "ok":

            raise TransactionError(
                "Invalid Gateway health response"
            )

        config = target["gateway"]

        expected_setup = (
            not config["enabled"]
            or not config["public_origins"]
        )

        actual_setup = (
            health.get("mode") == "setup"
        )

        if expected_setup != actual_setup:

            raise TransactionError(
                "Gateway runtime mode mismatch"
            )

    def journal_call(self, operation, *args, **kwargs):

        try:

            return operation(
                *args, **kwargs
            )

        except Exception as exc:

            # Do not assume whether an atomic rename
            # reached durable storage when fsync fails.

            raise JournalPersistenceError(
                "Transaction journal operation failed: "
                + type(exc).__name__
            ) from None

    def journal_phase(self, phase):

        if self.journal is None:

            raise JournalPersistenceError(
                "Transaction journal unavailable"
            )

        self.journal_call(
            self.journal.transition,
            phase,
        )

    def sync_live_configuration(self):

        # The journal commit marker must follow
        # durable configuration writes.

        for path in (
            self.settings,
            self.gateway,
        ):

            if path.is_symlink():

                raise JournalPersistenceError(
                    "Unsafe configuration path"
                )

            if not path.exists():

                continue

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

        self.journal_module[
            "fsync_directory"
        ](self.config)

    def begin_backup(self):

        if self.backup is not None or self.snapshots:

            raise TransactionError(
                "Unresolved transaction recovery state"
            )

        self.backup = Path(
            tempfile.mkdtemp(
                prefix=".config-transaction-",
                dir=self.root,
            )
        )

        os.chmod(self.backup, 0o700)

        self.journal = self.journal_call(
            self.journal_module["Journal"].create,
            self.backup,
            self.kind,
            self.core_before,
            self.gateway_before,
            self.expected_files,
        )

    def snapshot(self, path):

        if path in self.snapshots:
            return

        if path.is_symlink():

            raise TransactionError(
                "Unsafe configuration path"
            )

        if path.exists():

            if not path.is_file():

                raise TransactionError(
                    "Invalid configuration file"
                )

            destination = (
                self.backup / path.name
            )

            shutil.copyfile(
                path, destination
            )

            os.chmod(destination, 0o600)

            with destination.open("rb") as f:
                os.fsync(f.fileno())

            self.snapshots[path] = destination

        else:

            self.snapshots[path] = None

        self.journal_call(
            self.journal.record_snapshot,
            path.name,
            exists=self.snapshots[path] is not None,
        )

        self.write_recovery_manifest()

    def write_recovery_manifest(self):

        manifest = {
            "core_was_running": self.core_before,
            "gateway_was_running": self.gateway_before,
            "transaction": self.kind,
            "files": {
                path.name: (
                    saved.name
                    if saved is not None
                    else None
                )
                for path, saved
                in self.snapshots.items()
            },
        }

        self.gateway_manager["atomic_write"](
            self.backup / "recovery.json",
            manifest,
        )

    def restore_file(self, path, saved):

        if saved is None:

            path.unlink(missing_ok=True)

            self.journal_module[
                "fsync_directory"
            ](path.parent)

            return

        fd, temp = tempfile.mkstemp(
            prefix=".restore-",
            dir=path.parent,
        )

        try:

            with os.fdopen(fd, "wb") as output:

                with saved.open("rb") as original:

                    shutil.copyfileobj(
                        original, output
                    )

                output.flush()
                os.fsync(output.fileno())

            os.chmod(temp, 0o600)

            os.replace(temp, path)

            self.journal_module[
                "fsync_directory"
            ](path.parent)

        finally:

            if os.path.exists(temp):
                os.unlink(temp)

    def clean_backup(self):

        if self.backup is not None:

            self.journal_module[
                "cleanup_terminal"
            ](self.backup)

            self.backup = None

        self.snapshots.clear()

        self.journal = None

    def restore_service_states(self):

        if self.kind == "full":

            if self.core_before:

                self.run([
                    self.core, "core-start"
                ])

                if not self.core_running():

                    raise TransactionError(
                        "Core recovery failed"
                    )

        if self.kind in (
            "full", "gateway-only"
        ):

            if self.gateway_before:

                self.run([
                    self.proxy, "start"
                ])

                if not self.gateway_running():

                    raise TransactionError(
                        "Gateway recovery failed"
                    )

    def rollback(self):

        print(
            "[WARN] Configuration transaction rollback",
            file=sys.stderr,
        )

        if self.backup is None:

            raise TransactionError(
                "Transaction recovery record unavailable"
            )

        if self.journal is None:

            raise TransactionError(
                "Transaction journal unavailable"
            )

        # Lazy loading avoids a module initialization
        # dependency cycle. The existing transaction
        # object is reused; no transaction factory call
        # and no secondary lock acquisition are needed.

        recovery = runpy.run_path(
            str(
                self.base / "recovery-executor.py"
            )
        )

        executor = recovery["RecoveryExecutor"](
            self.root,
            mutation_lock_fd=self.mutation_lock_fd,
        )

        # Bound production transactions retain their
        # existing descriptor contract.

        if self.mutation_lock_fd is not None:

            executor.require_mutation_lock()

        name = self.backup.name

        journal = recovery["Journal"].open(
            self.backup
        )

        if journal.state() != self.journal.state():

            raise JournalPersistenceError(
                "Transaction journal changed unexpectedly"
            )

        plan = recovery["RECOVERY"][
            "restoration_plan"
        ](journal)

        if plan["decision"] != "restore":

            raise TransactionError(
                "Terminal transaction cannot be rolled back"
            )

        needs_transaction = (
            plan["stop_core"]
            or plan["stop_gateway"]
            or bool(plan["restore_files"])
        )

        transaction = None

        if needs_transaction:

            recovery["validate_live_paths"](
                self.root
            )

            if (
                self.settings
                != self.root / "config/settings.json"
                or self.gateway
                != self.root / "config/gateway.json"
            ):

                raise TransactionError(
                    "Unexpected rollback configuration paths"
                )

            transaction = self

        executor._restore_active_transaction(
            name,
            journal,
            transaction,
        )

        # Refresh the in-memory journal after the shared
        # engine has persisted the terminal marker.

        self.journal = self.journal_module[
            "Journal"
        ].open(self.backup)

        print("[OK] Original configuration restored")

    def validate_frozen_plan(self, plan):

        if not isinstance(plan, dict):
            raise TransactionError("Invalid frozen plan")

        if set(plan) != {
            "transaction", "core", "gateway", "actions"
        }:
            raise TransactionError(
                "Invalid frozen plan structure"
            )

        patch = runpy.run_path(
            str(self.base / "core-patch.py")
        )

        core = plan["core"]
        gateway = plan["gateway"]
        actions = plan["actions"]

        patch["validate_plan_patch"](core)

        if not isinstance(gateway, dict):
            raise TransactionError("Invalid Gateway plan")

        for key in (
            "changed",
            "migration_required",
            "restart_required",
            "write_required",
        ):

            if type(gateway.get(key)) is not bool:
                raise TransactionError(
                    "Invalid Gateway plan flag"
                )

        if (
            gateway["restart_required"]
            and not gateway["write_required"]
        ):
            raise TransactionError(
                "Invalid Gateway restart contract"
            )

        expected_kind = self.planner[
            "transaction_type"
        ](core, gateway)

        if plan["transaction"] != expected_kind:
            raise TransactionError(
                "Frozen transaction type mismatch"
            )

        expected_actions = {
            "write_core": core["changed"],
            "write_gateway": gateway["write_required"],
            "restart_core": core["changed"],
            "restart_gateway": (
                core["changed"]
                or gateway["restart_required"]
            ),
        }

        if (
            not isinstance(actions, dict)
            or set(actions) != set(expected_actions)
            or any(
                type(value) is not bool
                for value in actions.values()
            )
            or actions != expected_actions
        ):
            raise TransactionError(
                "Frozen transaction action mismatch"
            )

        for key in ("rpc_port", "peer_port"):

            value = core.get(key)

            if (
                type(value) is not int
                or not 1024 <= value <= 65535
            ):
                raise TransactionError(
                    "Invalid frozen Core port"
                )

        if core["rpc_port"] == core["peer_port"]:
            raise TransactionError(
                "Frozen Core port conflict"
            )

        target = gateway.get("target")

        if not isinstance(target, dict):
            raise TransactionError(
                "Missing frozen Gateway target"
            )

        version = target.get("schema_version")

        if type(version) is not int or version not in (1, 2):

            raise TransactionError(
                "Unsupported frozen Gateway schema"
            )

        if version == 2:

            bridge = runpy.run_path(
                str(self.base / "gateway-planner-v2.py")
            )

            bridge["validate_target"](target)

        # Existing v1 targets retain their established
        # validation contract below.

        upstream = target.get("upstream")

        if (
            not isinstance(upstream, dict)
            or upstream.get("host") != "127.0.0.1"
            or upstream.get("adapter") != "transmission"
            or upstream.get("entry") != "/transmission/web/"
            or type(upstream.get("port")) is not int
            or upstream["port"] != core["rpc_port"]
        ):
            raise TransactionError(
                "Invalid frozen Gateway upstream"
            )

        identity = target.get("application")

        if (
            not isinstance(identity, dict)
            or identity.get("appname") != "transmission-ee"
        ):
            raise TransactionError(
                "Invalid Gateway application identity"
            )

        gateway_config = target.get("gateway")

        if (
            not isinstance(gateway_config, dict)
            or gateway_config.get("prefix")
                != "/app/transmission-ee"
            or gateway_config.get("socket")
                != "transmission-gateway.sock"
        ):
            raise TransactionError(
                "Invalid Gateway runtime identity"
            )

        authentication = target.get("authentication")

        if (
            not isinstance(authentication, dict)
            or authentication.get("mode")
                != "basic-session"
        ):
            raise TransactionError(
                "Invalid Gateway authentication mode"
            )

        if gateway["write_required"] and self.gateway.exists():

            if self.gateway.is_symlink():

                raise TransactionError(
                    "Unsafe Gateway configuration path"
                )

            current = self.gateway_manager[
                "load_json"
            ](self.gateway)

            current_version = current.get(
                "schema_version", 1
            )

            if (
                type(current_version) is not int
                or current_version not in (1, 2)
            ):

                raise TransactionError(
                    "Unsupported current Gateway schema"
                )

            if current_version == 2 and version != 2:

                raise TransactionError(
                    "Frozen Gateway downgrade rejected"
                )

        return plan


    def write_frozen_core(self, core_plan):

        writer = runpy.run_path(
            str(self.base / "core-frozen-writer.py")
        )

        return writer["apply_frozen"](
            self.settings,
            core_plan,
        )


    def apply_frozen(self, plan):

        """Internal execution API.

        The trusted caller must authorize this plan
        and continuously hold lifecycle.lock.

        This method is not a public authorization
        or arbitrary plan execution endpoint.
        """

        plan = copy.deepcopy(plan)

        self.validate_frozen_plan(plan)

        return self._execute(
            plan,
            frozen=True,
        )

    def apply(self):

        if not self.settings.is_file():

            raise TransactionError(
                "Transmission settings missing"
            )

        plan = self.planner["create_plan"](
            self.root
        )

        return self._execute(
            plan,
            frozen=False,
        )

    def _execute(self, plan, frozen=False):

        if self.backup is not None or self.snapshots:

            raise TransactionError(
                "Previous transaction recovery is unresolved"
            )

        if not self.settings.is_file():

            raise TransactionError(
                "Transmission settings missing"
            )

        # Reject incomplete persistent transactions
        # before any new service or configuration change.

        self.journal_call(
            self.journal_module["assert_no_pending"],
            self.root,
        )

        self.kind = plan["transaction"]

        actions = plan["actions"]

        print(
            "[INFO] Transaction:", self.kind
        )

        if self.kind == "noop":

            print(
                "[OK] Configuration unchanged"
            )

            return

        if frozen and not actions["write_core"]:

            writer = runpy.run_path(
                str(
                    self.base
                    / "core-frozen-writer.py"
                )
            )

            current = writer["load_settings"](
                self.settings
            )

            writer["PATCH"]["merge_plan"](
                current,
                plan["core"],
            )

        self.core_before = self.core_running()

        self.gateway_before = (
            self.gateway_running()
        )

        self.expected_files = []

        if self.kind == "full":

            self.expected_files.append(
                "settings.json"
            )

        if actions["write_gateway"]:

            self.expected_files.append(
                "gateway.json"
            )

        self.begin_backup()

        try:

            # Gateway configuration can be captured
            # before stopping services.

            if actions["write_gateway"]:

                self.snapshot(self.gateway)

            if self.kind in (
                "full", "gateway-only"
            ):

                self.journal_phase("stopping")

                self.run([
                    self.proxy, "stop"
                ])

            if self.kind == "full":

                self.run([
                    self.core, "core-stop"
                ])

                # Transmission may flush settings
                # during its graceful shutdown.

                self.snapshot(self.settings)

                self.journal_phase("writing")

                # Revalidate after shutdown.

                if frozen:

                    self.write_frozen_core(
                        plan["core"]
                    )

                else:

                    self.run([
                        sys.executable,
                        self.manager,
                        "validate",
                    ])

                    self.run([
                        sys.executable,
                        self.manager,
                        "apply",
                    ])

                current = json.loads(
                    self.settings.read_text()
                )

                if (
                    current["rpc-port"]
                    != plan["core"]["rpc_port"]
                ):

                    raise TransactionError(
                        "Unexpected applied RPC port"
                    )

                if frozen and (
                    current.get("peer-port")
                    != plan["core"]["peer_port"]
                ):

                    raise TransactionError(
                        "Unexpected applied peer port"
                    )

            # Non-full transactions already have
            # all their snapshots at this point.

            if self.kind != "full":

                self.journal_phase("writing")

            if actions["write_gateway"]:

                target = plan["gateway"]["target"]

                if target.get("schema_version") == 2:

                    if not frozen:

                        raise TransactionError(
                            "Schema v2 requires frozen transaction"
                        )

                    writer = runpy.run_path(
                        str(
                            self.base
                            / "gateway-frozen-writer.py"
                        )
                    )

                    saved = self.snapshots[self.gateway]

                    expected = (
                        saved.read_bytes()
                        if saved is not None
                        else None
                    )

                    writer["apply_frozen"](
                        self.gateway,
                        target,
                        expected,
                    )

                else:

                    self.gateway_manager[
                        "save_config"
                    ](
                        self.gateway,
                        target,
                    )

            self.journal_phase("starting")

            if (
                self.kind == "full"
                and self.core_before
            ):

                self.run([
                    self.core, "core-start"
                ])

                if not self.core_running():

                    raise TransactionError(
                        "Core health check failed"
                    )

            # Preserve the original stopped state.
            #
            # If the core was running, a requested
            # Gateway change may recover an earlier
            # degraded Gateway service.

            start_gateway = (
                self.kind in (
                    "full", "gateway-only"
                )
                and (
                    self.core_before
                    or self.gateway_before
                )
            )

            if start_gateway:

                self.run([
                    self.proxy, "start"
                ])

                self.check_gateway(
                    plan["gateway"]["target"]
                )

            self.journal_phase("verifying")

            self.sync_live_configuration()

            # Once this succeeds, rollback is prohibited.

            self.journal_phase("committed")

        except JournalPersistenceError:

            # A failed journal write can have an ambiguous
            # durability outcome. Never guess or clean up.

            print(
                "[RECOVERY] Journal durability uncertain",
                file=sys.stderr,
            )

            print(
                "[RECOVERY]",
                self.backup,
                file=sys.stderr,
            )

            raise

        except Exception:

            try:

                self.rollback()

            except Exception:

                print(
                    "[FAIL] Automatic rollback failed",
                    file=sys.stderr,
                )

                print(
                    "[RECOVERY]",
                    self.backup,
                    file=sys.stderr,
                )

                raise

            else:

                try:

                    self.clean_backup()

                except Exception:

                    print(
                        "[WARN] Rolled-back transaction "
                        "backup cleanup failed",
                        file=sys.stderr,
                    )

            raise

        # Successful configuration and service recovery
        # must not be undone by backup cleanup failure.

        try:

            self.clean_backup()

        except Exception:

            print(
                "[WARN] Committed transaction backup cleanup failed",
                file=sys.stderr,
            )

        print(
            "[OK] Configuration transaction committed"
        )


def main():

    root = Path(
        os.environ["TRIM_PKGVAR"]
    )

    transaction = Transaction(root)

    mutation = transaction.mutation_module

    if "FNOS_MUTATION_LOCK_FD" in os.environ:

        descriptor = mutation[
            "inherited_descriptor"
        ](
            root.resolve()
        )

        if descriptor is None:

            raise TransactionError(
                "Invalid inherited lifecycle lock"
            )

        transaction.bind_mutation_lock(
            descriptor
        )

        transaction.apply()

        return

    # An independent legacy invocation must acquire
    # the same lifecycle lock as the native and V2
    # entry points.
    #
    # The lock remains held throughout apply(), and
    # short-lived mutation children inherit its FD.
    #
    # Never silently execute an unbound transaction.

    with mutation["acquire_lock"](
        root.resolve()
    ) as descriptor:

        transaction.bind_mutation_lock(
            descriptor
        )

        transaction.apply()


if __name__ == "__main__":

    try:

        main()

    except Exception as exc:

        message = (
            "配置事务失败: "
            + type(exc).__name__
        )

        print(
            "[FAIL]", message,
            file=sys.stderr,
        )

        logfile = os.environ.get(
            "TRIM_TEMP_LOGFILE"
        )

        if logfile:

            try:
                Path(logfile).write_text(
                    message + "\n"
                )
            except OSError:
                pass

        sys.exit(1)
