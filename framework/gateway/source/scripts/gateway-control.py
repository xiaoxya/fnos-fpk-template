#!/usr/bin/env python3

import argparse
import errno
import fcntl
import hashlib
import http.client
import json
import os
import runpy
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time

from contextlib import contextmanager
from pathlib import Path


BASE = Path(__file__).resolve().parent

runtime = runpy.run_path(
    str(BASE / "gateway-runtime.py")
)

START_TIMEOUT = 15
STOP_TIMEOUT = 10
LOCK_TIMEOUT = 30


class ControlError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise ControlError(message)


def process_info(pid):

    require(
        type(pid) is int and pid > 1,
        "Invalid process identifier",
    )

    root = Path("/proc") / str(pid)

    try:
        raw = (root / "stat").read_text()

        fields = raw[
            raw.rfind(")") + 2:
        ].split()

        if fields[0] in ("Z", "X"):
            return None

        executable = os.readlink(
            root / "exe"
        )

        return {
            "pid": pid,
            "start_time": fields[19],
            "executable": executable,
            "uid": root.stat().st_uid,
        }

    except (FileNotFoundError, ProcessLookupError):
        return None


def same_process(record):

    current = process_info(
        record["pid"]
    )

    return current == record


def safe_signal(record, sig):

    if not same_process(record):
        return False

    require(
        hasattr(os, "pidfd_open")
        and hasattr(signal, "pidfd_send_signal"),
        "PIDFD support is required",
    )

    try:
        fd = os.pidfd_open(
            record["pid"]
        )
    except ProcessLookupError:
        return False

    try:
        if not same_process(record):
            return False

        try:
            signal.pidfd_send_signal(
                fd, sig
            )
        except ProcessLookupError:
            return False

        return True

    finally:
        os.close(fd)


def atomic_json(path, data):

    fd, temporary = tempfile.mkstemp(
        prefix=".gateway-state-",
        dir=path.parent,
    )

    try:
        with os.fdopen(
            fd, "w", encoding="utf-8"
        ) as f:

            json.dump(data, f)
            f.write("\n")
            f.flush()

            os.fsync(f.fileno())

        os.chmod(temporary, 0o600)
        os.replace(temporary, path)

        directory = os.open(
            path.parent,
            os.O_RDONLY | os.O_DIRECTORY,
        )

        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextmanager
def lifecycle_lock(path, timeout=LOCK_TIMEOUT):

    fd = os.open(
        path,
        os.O_CREAT
        | os.O_RDWR
        | os.O_NOFOLLOW
        | os.O_NONBLOCK,
        0o600,
    )

    acquired = False

    try:
        metadata = os.fstat(fd)

        require(
            stat.S_ISREG(metadata.st_mode)
            and metadata.st_nlink == 1
            and metadata.st_uid == os.geteuid(),
            "Unsafe lifecycle lock",
        )

        deadline = (
            time.monotonic() + timeout
        )

        while True:

            try:
                fcntl.flock(
                    fd,
                    fcntl.LOCK_EX
                    | fcntl.LOCK_NB,
                )

                acquired = True
                break

            except BlockingIOError:

                require(
                    time.monotonic() < deadline,
                    "Gateway lifecycle lock timeout",
                )

                time.sleep(0.1)

        yield

    finally:
        if acquired:
            fcntl.flock(
                fd, fcntl.LOCK_UN
            )

        os.close(fd)


class UnixHTTPConnection(
    http.client.HTTPConnection
):

    def __init__(self, path, timeout=2):

        super().__init__(
            "localhost",
            timeout=timeout,
        )

        self.socket_path = str(path)

    def connect(self):

        self.sock = socket.socket(
            socket.AF_UNIX,
            socket.SOCK_STREAM,
        )

        self.sock.settimeout(
            self.timeout
        )

        self.sock.connect(
            self.socket_path
        )


def health_check(path, route):

    conn = UnixHTTPConnection(path)

    try:
        conn.request(
            "GET",
            route,
            headers={
                "Connection": "close",
            },
        )

        response = conn.getresponse()

        require(
            response.status == 200,
            "Gateway health HTTP failure",
        )

        raw = response.read(8193)

        require(
            len(raw) <= 8192,
            "Gateway health response too large",
        )

        result = json.loads(raw)

        require(
            type(result) is dict
            and result.get("status") == "ok",
            "Invalid Gateway health response",
        )

        return result

    finally:
        conn.close()


def socket_is_live(path):

    with socket.socket(
        socket.AF_UNIX,
        socket.SOCK_STREAM,
    ) as client:

        client.settimeout(1)

        try:
            client.connect(str(path))

            return True

        except OSError as exc:

            if exc.errno in (
                errno.ENOENT,
                errno.ECONNREFUSED,
            ):
                return False

            raise


def clean_stale_socket(path):

    path = Path(path)

    require(
        not path.is_symlink(),
        "Unsafe socket symlink",
    )

    try:
        original = path.lstat()
    except FileNotFoundError:
        return

    require(
        stat.S_ISSOCK(original.st_mode)
        and original.st_uid == os.geteuid(),
        "Unsafe socket ownership or type",
    )

    require(
        not socket_is_live(path),
        "Existing socket is in use",
    )

    current = path.lstat()

    require(
        current.st_dev == original.st_dev
        and current.st_ino == original.st_ino,
        "Socket changed during inspection",
    )

    path.unlink()


def plan_hash(plan):

    return hashlib.sha256(
        json.dumps(
            plan["argv"],
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


class Controller:

    def __init__(self, app, var, config):

        self.app = runtime[
            "validate_directory"
        ](app)

        self.var = runtime[
            "validate_directory"
        ](var)

        require(
            self.app != self.var,
            "Application and data directories must differ",
        )

        self.config = Path(config)

        self.state = (
            self.var / "gateway-state.json"
        )

        self.lock = (
            self.var / "gateway-lifecycle.lock"
        )

        self.binary = (
            self.app / "bin/fnos-fpk-gateway"
        )

    def plan(self):

        config = runtime[
            "load_config"
        ](self.config)

        return runtime[
            "build_launch_plan"
        ](
            config,
            self.app,
            self.var,
            binary=self.binary,
        )

    def load_state(self):

        if not self.state.exists():

            require(
                not self.state.is_symlink(),
                "Unsafe state file",
            )

            return None

        fd = os.open(
            self.state,
            os.O_RDONLY
            | os.O_NOFOLLOW
            | os.O_NONBLOCK,
        )

        with os.fdopen(
            fd, "r", encoding="utf-8"
        ) as f:

            metadata = os.fstat(
                f.fileno()
            )

            require(
                stat.S_ISREG(metadata.st_mode)
                and metadata.st_uid == os.geteuid()
                and metadata.st_nlink == 1
                and metadata.st_size <= 16384,
                "Unsafe Gateway state file",
            )

            data = json.load(f)

        require(
            type(data) is dict
            and data.get("version") == 1,
            "Invalid Gateway state",
        )

        record = data["process"]

        require(
            type(record["pid"]) is int
            and record["pid"] > 1
            and record["uid"] == os.geteuid()
            and record["executable"]
                == str(self.binary.resolve()),
            "Gateway process identity mismatch",
        )

        path = Path(data["socket"])

        require(
            path.parent == self.app
            and path.name.endswith(".sock"),
            "Unsafe state socket path",
        )

        require(
            data["health_path"].startswith(
                "/app/"
            )
            and data["health_path"].endswith(
                "/health"
            ),
            "Invalid health path",
        )

        return data

    def verify_health(self, state):

        require(
            same_process(state["process"]),
            "Gateway process not running",
        )

        result = health_check(
            state["socket"],
            state["health_path"],
        )

        actual_mode = (
            "setup"
            if result.get("mode") == "setup"
            else "proxy"
        )

        require(
            actual_mode == state["mode"],
            "Gateway runtime mode mismatch",
        )

        return result

    def status(self):

        state = self.load_state()

        if (
            state is None
            or not same_process(state["process"])
        ):

            return {
                "status": "stopped",
            }

        try:
            health = self.verify_health(state)

        except (
            OSError,
            ValueError,
            ControlError,
            http.client.HTTPException,
        ):

            return {
                "status": "unhealthy",
                "pid": state["process"]["pid"],
                "mode": state["mode"],
            }

        return {
            "status": "running",
            "pid": state["process"]["pid"],
            "mode": state["mode"],
            "health": health,
        }

    def stop(self):

        state = self.load_state()

        if state is None:

            print("[OK] Gateway already stopped")
            return

        record = state["process"]

        if same_process(record):

            safe_signal(
                record,
                signal.SIGTERM,
            )

            deadline = (
                time.monotonic()
                + STOP_TIMEOUT
            )

            while same_process(record):

                require(
                    time.monotonic() < deadline,
                    "Gateway shutdown timeout; state retained",
                )

                time.sleep(0.1)

        clean_stale_socket(
            state["socket"]
        )

        self.state.unlink(
            missing_ok=True
        )

        print("[OK] Gateway stopped")

    def start(self):

        plan = self.plan()

        old = self.load_state()

        if old is not None:

            if same_process(old["process"]):

                self.verify_health(old)

                require(
                    old["plan_hash"]
                    == plan_hash(plan),
                    "Configuration changed; use restart",
                )

                print(
                    "[OK] Gateway already running"
                )

                return

            self.stop()

        socket_path = Path(plan["socket"])

        clean_stale_socket(socket_path)

        process = subprocess.Popen(
            plan["argv"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=self.app,
            env=runtime["clean_environment"](),
            start_new_session=True,
            close_fds=True,
            umask=0o077,
        )

        record = None

        try:
            deadline = (
                time.monotonic()
                + START_TIMEOUT
            )

            while time.monotonic() < deadline:

                require(
                    process.poll() is None,
                    "Gateway exited during startup",
                )

                record = process_info(
                    process.pid
                )

                if (
                    record is not None
                    and record["executable"]
                        == str(self.binary.resolve())
                ):
                    break

                time.sleep(0.05)

            require(
                record is not None
                and record["executable"]
                    == str(self.binary.resolve())
                and record["uid"] == os.geteuid(),
                "Gateway process identity validation failed",
            )

            state = {
                "version": 1,
                "process": record,
                "socket": str(socket_path),
                "health_path": plan["health_path"],
                "mode": plan["mode"],
                "plan_hash": plan_hash(plan),
            }

            atomic_json(
                self.state, state
            )

            healthy = False

            while time.monotonic() < deadline:

                require(
                    process.poll() is None,
                    "Gateway exited during startup",
                )

                try:
                    self.verify_health(state)
                    healthy = True
                    break

                except (
                    OSError,
                    ValueError,
                    ControlError,
                    http.client.HTTPException,
                ):

                    time.sleep(0.1)

            require(
                healthy,
                "Gateway startup health timeout",
            )

            metadata = socket_path.lstat()

            require(
                stat.S_ISSOCK(metadata.st_mode)
                and metadata.st_uid == os.geteuid(),
                "Unsafe Gateway socket",
            )

            group = self.app.stat().st_gid

            os.chown(
                socket_path, -1, group
            )

            os.chmod(
                socket_path, 0o660
            )

            print(
                "[OK] Gateway started:",
                process.pid,
            )

        except Exception:

            # The Popen child has not been detached
            # from identity tracking in this invocation.

            if process.poll() is None:

                process.terminate()

                try:
                    process.wait(timeout=STOP_TIMEOUT)

                except subprocess.TimeoutExpired:

                    print(
                        "[WARN] Startup cleanup timed out; "
                        "process state retained",
                        file=sys.stderr,
                    )

                    raise

            clean_stale_socket(socket_path)

            self.state.unlink(
                missing_ok=True
            )

            raise

    def restart(self):

        # Validate the new configuration before stopping
        # the existing Gateway.

        self.plan()

        self.stop()
        self.start()


def main():

    parser = argparse.ArgumentParser(
        description="Generic fnOS Gateway lifecycle controller"
    )

    parser.add_argument(
        "command",
        choices=[
            "start",
            "stop",
            "restart",
            "status",
            "health",
            "plan",
        ],
    )

    parser.add_argument(
        "--app-dir",
        default=os.environ.get("TRIM_APPDEST"),
    )

    parser.add_argument(
        "--var-dir",
        default=os.environ.get("TRIM_PKGVAR"),
    )

    parser.add_argument("--config")

    args = parser.parse_args()

    require(
        bool(args.app_dir)
        and bool(args.var_dir),
        "Application and data directories required",
    )

    config = (
        args.config
        or str(
            Path(args.var_dir)
            / "config/gateway.json"
        )
    )

    controller = Controller(
        args.app_dir,
        args.var_dir,
        config,
    )

    if args.command == "plan":

        print(json.dumps(
            controller.plan(),
            ensure_ascii=False,
            indent=4,
        ))

        return 0

    require(
        os.geteuid() != 0,
        "Gateway controller must not run as root",
    )

    os.umask(0o077)

    with lifecycle_lock(controller.lock):

        if args.command == "start":

            controller.start()

        elif args.command == "stop":

            controller.stop()

        elif args.command == "restart":

            controller.restart()

        elif args.command == "status":

            result = controller.status()

            print(json.dumps(
                result,
                ensure_ascii=False,
                indent=4,
            ))

            return {
                "running": 0,
                "stopped": 3,
                "unhealthy": 4,
            }[result["status"]]

        elif args.command == "health":

            state = controller.load_state()

            require(
                state is not None,
                "Gateway not running",
            )

            print(json.dumps(
                controller.verify_health(state),
                ensure_ascii=False,
                indent=4,
            ))

    return 0


if __name__ == "__main__":

    try:
        sys.exit(main())

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        ControlError,
        subprocess.SubprocessError,
        http.client.HTTPException,
    ) as exc:

        print(
            "[FAIL]", str(exc),
            file=sys.stderr,
        )

        sys.exit(1)
