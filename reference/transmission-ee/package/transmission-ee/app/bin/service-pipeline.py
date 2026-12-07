#!/usr/bin/env python3

"""Internal service and log collector startup pipeline.

Use an anonymous pipe rather than a named FIFO.

The service launcher inherits the lifecycle lock until
successful exec. The log collector never inherits it.

Callers must hold lifecycle.lock throughout startup.
This module does not declare a service healthy.
"""

import os
import runpy
import subprocess
import sys

from pathlib import Path


BASE = Path(__file__).resolve().parent

MUTATION = runpy.run_path(
    str(BASE / "mutation-process.py")
)

LAUNCH = BASE / "service-launch.py"


class PipelineError(RuntimeError):
    pass


def require(condition, message):

    if not condition:
        raise PipelineError(message)


def terminate_child(process):

    if process is None:
        return

    if process.poll() is not None:
        return

    process.terminate()

    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=3)


def start_pipeline(
    root,
    descriptor,
    pid_file,
    service_command,
    logger_command,
    *,
    environment=None,
    cwd=None,
):

    root = MUTATION["validate_root"](root)

    service = MUTATION["normalize_command"](
        service_command
    )

    logger = MUTATION["normalize_command"](
        logger_command
    )

    require(
        pid_file in {"app.pid", "gateway.pid"},
        "Unsupported service PID filename",
    )

    target = root / pid_file

    require(
        not target.exists()
        and not target.is_symlink(),
        "Service PID record already exists",
    )

    env = MUTATION["mutation_environment"](
        root,
        descriptor,
        environment,
    )

    read_fd, write_fd = os.pipe2(
        os.O_CLOEXEC
    )

    collector = None
    process = None

    try:

        # The collector receives only the read side.
        # No lifecycle lock or pipe write side survives.

        collector = MUTATION["spawn_service"](
            logger,
            environment=env,
            cwd=cwd,
            stdin=read_fd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        os.close(read_fd)
        read_fd = None

        # The startup helper receives the write side
        # as stdout and stderr and retains the lock
        # until it publishes its PID and execs.

        process = subprocess.Popen(
            [
                sys.executable,
                "-I",
                str(LAUNCH),
                "--root",
                str(root),
                "--pid-file",
                pid_file,
                "--",
                *service,
            ],
            env=env,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=write_fd,
            stderr=write_fd,
            close_fds=True,
            pass_fds=(descriptor,),
            start_new_session=True,
        )

        os.close(write_fd)
        write_fd = None

        return {
            "service": process,
            "collector": collector,
            "pid_file": target,
        }

    except BaseException:

        # Only terminate direct children created by
        # this invocation. Preserve PID evidence.

        try:
            terminate_child(process)
        finally:
            terminate_child(collector)

        raise

    finally:

        if read_fd is not None:
            os.close(read_fd)

        if write_fd is not None:
            os.close(write_fd)


def controller_start(kind, arguments):

    """Start a designated packaged service.

    Executable paths and logger commands are selected
    internally. The controller supplies service arguments.
    """

    require(
        kind in {"core", "gateway"},
        "Unsupported service type",
    )

    require(
        os.geteuid() != 0,
        "Refusing to launch packaged service as root",
    )

    root_value = os.environ.get("TRIM_PKGVAR")
    app_value = os.environ.get("TRIM_APPDEST")

    require(
        bool(root_value) and bool(app_value),
        "Missing platform runtime environment",
    )

    root = MUTATION["validate_root"](
        Path(root_value)
    )

    app = Path(app_value)

    require(
        app.is_absolute() and app.is_dir(),
        "Invalid application directory",
    )

    require(
        (app / "bin").resolve() == BASE,
        "Application executable directory mismatch",
    )

    descriptor = MUTATION["inherited_descriptor"](
        root
    )

    require(
        descriptor is not None,
        "Inherited lifecycle lock required",
    )

    python = "/usr/bin/python3"

    if kind == "core":

        require(
            not arguments,
            "Unexpected Core arguments",
        )

        pid_file = "app.pid"

        command = [
            str(app / "bin/transmission-daemon"),
            "--foreground",
            "--config-dir",
            str(root / "config"),
        ]

        logger = [
            python,
            "-I",
            str(app / "bin/log-writer.py"),
            str(root / "transmission.log"),
        ]

    else:

        require(
            bool(arguments),
            "Missing Gateway arguments",
        )

        pid_file = "gateway.pid"

        command = [
            str(app / "bin/fnos-fpk-gateway"),
            *arguments,
        ]

        logger = [
            python,
            "-I",
            str(app / "bin/gateway-diagnostic.py"),
            "stream",
            str(root / "gateway-startup.log"),
        ]

    require(
        os.access(command[0], os.X_OK),
        "Service executable unavailable",
    )

    require(
        Path(logger[2]).is_file(),
        "Service logger unavailable",
    )

    result = start_pipeline(
        root,
        descriptor,
        pid_file,
        command,
        logger,
        cwd=str(app),
    )

    service = result["service"]
    collector = result["collector"]
    target = result["pid_file"]

    import time

    # Wait for durable PID publication and executable
    # replacement before returning to the Shell controller.

    deadline = time.monotonic() + 5

    expected = Path(command[0]).resolve()

    try:

        while time.monotonic() < deadline:

            require(
                service.poll() is None,
                "Service exited during launch",
            )

            require(
                collector.poll() is None,
                "Log collector exited during launch",
            )

            try:

                published = int(
                    target.read_text().strip()
                )

                executable = Path(
                    os.readlink(
                        f"/proc/{service.pid}/exe"
                    )
                ).resolve()

                if (
                    published == service.pid
                    and executable == expected
                ):

                    return service.pid

            except (
                FileNotFoundError,
                ProcessLookupError,
                ValueError,
            ):

                pass

            time.sleep(0.025)

        raise PipelineError(
            "Service launch handoff timed out"
        )

    except BaseException:

        # These are direct children created by the
        # current launcher, not arbitrary PID records.

        try:
            terminate_child(service)
        finally:
            terminate_child(collector)

        # Retain published PID evidence for controlled
        # stale-record inspection.

        raise


def main():

    arguments = sys.argv[1:]

    require(
        bool(arguments),
        "Missing service type",
    )

    kind = arguments[0]
    service_arguments = arguments[1:]

    if (
        service_arguments
        and service_arguments[0] == "--"
    ):

        service_arguments = service_arguments[1:]

    pid = controller_start(
        kind,
        service_arguments,
    )

    print(pid, flush=True)

    return 0


if __name__ == "__main__":

    try:

        sys.exit(main())

    except Exception as exc:

        print(
            "[FAIL] Service pipeline: "
            + type(exc).__name__,
            file=sys.stderr,
        )

        sys.exit(1)
