#!/usr/bin/env python3

"""Phase-aware durable transaction recovery.

This internal API must not be exposed to an automatic
production recovery entry point until orphaned mutation
processes have been reliably excluded.

The caller must continuously hold lifecycle.lock.

No command-line mutation interface is provided.
"""

import os
import runpy
import stat

from pathlib import Path


BASE = Path(__file__).resolve().parent

RECOVERY = runpy.run_path(
    str(BASE / "transaction-recovery.py")
)

Journal = RECOVERY["Journal"]

JOURNAL = RECOVERY["JOURNAL"]

MUTATION = runpy.run_path(
    str(BASE / "mutation-process.py")
)


class RecoveryExecutionError(RuntimeError):
    pass


def require(condition, message):

    if not condition:

        raise RecoveryExecutionError(message)


def validate_live_paths(root):

    root = JOURNAL["safe_directory"](root)

    config = JOURNAL["safe_directory"](
        root / "config"
    )

    for name in (
        "settings.json",
        "gateway.json",
    ):

        path = config / name

        try:

            info = path.lstat()

        except FileNotFoundError:

            continue

        require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.geteuid()
            and info.st_nlink == 1
            and not info.st_mode & 0o022,
            "Unsafe live configuration path: " + name,
        )

    return config


def make_transaction(root):

    namespace = runpy.run_path(
        str(BASE / "config-transaction.py")
    )

    return namespace["Transaction"](
        root,
        BASE,
    )


class RecoveryExecutor:

    def __init__(
        self,
        root,
        transaction_factory=None,
        *,
        mutation_lock_fd=None,
    ):

        self.root = JOURNAL["safe_directory"](
            Path(root)
        )

        self.transaction_factory = (
            make_transaction
            if transaction_factory is None
            else transaction_factory
        )

        self.mutation_lock_fd = mutation_lock_fd

    def require_mutation_lock(self):

        descriptor = self.mutation_lock_fd

        require(
            type(descriptor) is int
            and descriptor >= 3,
            "Recovery requires a valid lifecycle lock FD",
        )

        try:

            environment = MUTATION[
                "mutation_environment"
            ](
                self.root.resolve(),
                descriptor,
                {},
            )

            require(
                environment.get(
                    "FNOS_MUTATION_LOCK_FD"
                ) == str(descriptor),
                "Recovery lifecycle lock validation failed",
            )

        except (
            OSError,
            ValueError,
            RuntimeError,
            TypeError,
        ) as exc:

            raise RecoveryExecutionError(
                "Recovery lifecycle lock validation failed"
            ) from exc

        return descriptor

    def stop_gateway(self, tx):

        tx.run([
            tx.proxy,
            "stop",
        ])

        require(
            not tx.gateway_running(),
            "Gateway did not stop during recovery",
        )

    def stop_core(self, tx):

        tx.run([
            tx.core,
            "core-stop",
        ])

        require(
            not tx.core_running(),
            "Core did not stop during recovery",
        )

    def start_core(self, tx):

        tx.run([
            tx.core,
            "core-start",
        ])

        require(
            tx.core_running(),
            "Core did not recover",
        )

    def start_gateway(self, tx):

        tx.run([
            tx.proxy,
            "start",
        ])

        require(
            tx.gateway_running(),
            "Gateway did not recover",
        )

    def verify_state(self, tx, plan):

        if not plan["preserve_core"]:

            require(
                tx.core_running()
                == plan["start_core"],
                "Recovered Core state mismatch",
            )

        if not plan["preserve_gateway"]:

            require(
                tx.gateway_running()
                == plan["start_gateway"],
                "Recovered Gateway state mismatch",
            )

    def restore_files(
        self,
        tx,
        journal,
        plan,
    ):

        snapshots = journal.verify_snapshots(
            require_complete=True
        )

        paths = {
            "settings.json": tx.settings,
            "gateway.json": tx.gateway,
        }

        for name in plan["restore_files"]:

            require(
                name in paths
                and name in snapshots,
                "Invalid recovery snapshot scope",
            )

            tx.restore_file(
                paths[name],
                snapshots[name],
            )

        # Verify restored contents before service start.
        # Transmission may legitimately rewrite settings
        # after it resumes execution.

        state = journal.state()

        for name in plan["restore_files"]:

            path = paths[name]

            record = state["snapshots"][name]

            if not record["exists"]:

                require(
                    not path.exists()
                    and not path.is_symlink(),
                    "Absent configuration was not restored",
                )

                continue

            data = JOURNAL["read_private_file"](
                path,
                JOURNAL["MAX_SNAPSHOT"],
            )

            require(
                len(data) == record["size"]
                and JOURNAL["digest"](data)
                == record["sha256"],
                "Restored configuration integrity mismatch",
            )

    def recover_active(self, name):

        descriptor = self.require_mutation_lock()

        require(RECOVERY['valid_name'](name, RECOVERY['ACTIVE_PREFIX']), 'Invalid active recovery record')

        journal = Journal.open(self.root / name)

        plan = RECOVERY['restoration_plan'](journal)

        require(plan['decision'] == 'restore', 'Record is not an active transaction')

        needs_services = plan['stop_core'] or plan['stop_gateway']

        needs_restore = bool(plan['restore_files'])

        tx = None

        if needs_services or needs_restore:
            validate_live_paths(self.root)
            tx = self.transaction_factory(self.root)
            require(Path(tx.settings) == self.root / 'config/settings.json' and Path(tx.gateway) == self.root / 'config/gateway.json', 'Unexpected transaction recovery paths')
            tx.bind_mutation_lock(descriptor)
            require(tx.mutation_lock_fd == descriptor, 'Recovery transaction lock binding failed')

        return self._restore_active_transaction(
            name, journal, tx,
        )


    def _restore_active_transaction(
        self, name, journal, tx,
    ):

        """Internal restoration engine.

        The caller must already own the lifecycle
        operation and validate the transaction.
        This is not an independent recovery entry.
        """

        if journal.phase != 'rolling_back':
            journal.transition('rolling_back')

        journal = Journal.open(self.root / name)

        plan = RECOVERY['restoration_plan'](journal)

        if tx is not None:
            if plan['stop_gateway']:
                self.stop_gateway(tx)
            if plan['stop_core']:
                self.stop_core(tx)
            if plan['restore_files']:
                self.restore_files(tx, journal, plan)
            tx.sync_live_configuration()
            if plan['start_core']:
                self.start_core(tx)
            if plan['start_gateway']:
                self.start_gateway(tx)
            self.verify_state(tx, plan)
            tx.sync_live_configuration()

        journal.transition('rolled_back')

        return {'name': name, 'status': 'rolled_back', 'restored_files': list(plan['restore_files']), 'core_affected': not plan['preserve_core'], 'gateway_affected': not plan['preserve_gateway']}

    def execute_locked(
        self,
        *,
        mutation_processes_quiescent=False,
    ):

        """Execute recovery under an externally held lock.

        The caller must independently establish that no
        previously orphaned mutation process can continue.

        The explicit argument records that precondition;
        it is not itself proof of process isolation.
        """

        require(
            mutation_processes_quiescent is True,
            "Mutation process isolation not established",
        )

        self.require_mutation_lock()

        plan = RECOVERY[
            "preview"
        ](self.root)

        require(
            plan["status"] != "blocked",
            "Recovery requires manual review",
        )

        restored = None

        if plan["status"] == "recovery-required":

            restored = self.recover_active(
                plan["active"]
            )

        # Do not clean anything until restoration
        # succeeds and the terminal marker is durable.

        self.require_mutation_lock()

        result = RECOVERY[
            "cleanup_only"
        ](self.root)

        return {
            "status": "clean",
            "restored": restored,
            "cleaned": result["cleaned"],
        }


def recover_with_lock(
    root,
    *,
    mutation_processes_quiescent=False,
    transaction_factory=None,
    lock_factory=None,
):

    require(
        mutation_processes_quiescent is True,
        "Mutation process isolation not established",
    )

    root = JOURNAL["safe_directory"](
        Path(root)
    )

    if lock_factory is None:

        coordinator = runpy.run_path(
            str(
                BASE
                / "config-authorized-transaction.py"
            )
        )

        lock_factory = coordinator[
            "lifecycle_lock"
        ]

    with lock_factory(root) as descriptor:

        executor = RecoveryExecutor(
            root,
            transaction_factory,
            mutation_lock_fd=descriptor,
        )

        return executor.execute_locked(
            mutation_processes_quiescent=True,
        )
