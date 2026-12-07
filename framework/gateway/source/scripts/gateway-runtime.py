#!/usr/bin/env python3

import argparse
import json
import os
import platform
import runpy
import stat
import sys

from pathlib import Path


BASE = Path(__file__).resolve().parent

schema = runpy.run_path(
    str(BASE / "config-compat.py")
)

validate_config = schema["validate_config"]
load_config = schema["load_config"]
runtime_mode = schema["runtime_mode"]


class RuntimeErrorConfig(ValueError):
    pass


def require(condition, message):

    if not condition:
        raise RuntimeErrorConfig(message)


def validate_directory(value):

    path = Path(value)

    require(
        path.is_absolute(),
        "Runtime directory must be absolute",
    )

    require(
        path.is_dir(),
        "Runtime directory does not exist",
    )

    return path.resolve(strict=True)


def validate_socket_path(app, name):

    app = Path(app)

    require(
        type(name) is str
        and name
        and Path(name).name == name
        and name not in (".", "..")
        and name.endswith(".sock"),
        "Invalid socket name",
    )

    path = app / name

    require(
        len(os.fsencode(str(path))) <= 107,
        "Unix socket path exceeds Linux limit",
    )

    if path.is_symlink():

        raise RuntimeErrorConfig(
            "Socket must not be a symbolic link"
        )

    if path.exists():

        require(
            stat.S_ISSOCK(path.lstat().st_mode),
            "Socket path is occupied by another file",
        )

    return path


def normalize_architecture(value):

    aliases = {
        "x86_64": "amd64",
        "amd64": "amd64",
        "aarch64": "arm64",
        "arm64": "arm64",
    }

    architecture = aliases.get(value.lower())

    require(
        architecture is not None,
        "Unsupported host architecture",
    )

    return architecture


def read_elf_architecture(path):

    with Path(path).open("rb") as f:

        header = f.read(64)

    require(
        len(header) >= 64
        and header[:4] == b"\x7fELF",
        "Gateway binary is not ELF",
    )

    require(
        header[4] == 2,
        "Gateway binary must be 64-bit ELF",
    )

    require(
        header[5] == 1,
        "Gateway binary must be little-endian",
    )

    require(
        header[6] == 1,
        "Unsupported ELF version",
    )

    machine = int.from_bytes(
        header[18:20], "little"
    )

    architectures = {
        62: "amd64",
        183: "arm64",
    }

    value = architectures.get(machine)

    require(
        value is not None,
        "Unsupported ELF machine architecture",
    )

    return value


def validate_binary(path, architecture=None):

    path = Path(path)

    require(
        path.is_absolute(),
        "Binary path must be absolute",
    )

    require(
        not path.is_symlink()
        and path.is_file(),
        "Gateway binary missing or invalid",
    )

    require(
        os.access(path, os.X_OK),
        "Gateway binary is not executable",
    )

    actual = read_elf_architecture(path)

    expected = normalize_architecture(
        architecture or platform.machine()
    )

    require(
        actual == expected,
        f"Gateway architecture mismatch: "
        f"expected {expected}, found {actual}",
    )

    return actual


def clean_environment(source=None):

    env = dict(
        os.environ if source is None else source
    )

    for key in (
        "LD_LIBRARY_PATH",
        "LD_PRELOAD",
        "LD_AUDIT",
        "LD_DEBUG",
        "LD_DEBUG_OUTPUT",
        "LD_PROFILE",
        "LD_PROFILE_OUTPUT",
    ):

        env.pop(key, None)

    return env


def setup_arguments():

    return [
        "--mode", "test",
        "--setup-page",
    ]


def transmission_arguments(config):

    gateway = config["gateway"]
    upstream = config["upstream"]

    args = [
        "--mode", "proxy",
        "--adapter", "transmission",
        "--auth", "basic-session",
        "--public-origin",
        ",".join(gateway["public_origins"]),
        "--upstream",
        f"http://127.0.0.1:{upstream['port']}",
        "--entry", upstream["entry"],
    ]

    if gateway["allow_http"]:

        args.append("--allow-http")

    return args


def adapter_arguments(config):

    mode = runtime_mode(config)

    if mode == "setup":

        return setup_arguments()

    adapter = config["upstream"]["adapter"]

    if adapter == "transmission":

        return transmission_arguments(config)

    raise RuntimeErrorConfig(
        "No reviewed runtime adapter available"
    )


def build_launch_plan(
    config,
    app_dir,
    var_dir,
    binary=None,
    architecture=None,
):

    # Validate all persistent metadata before
    # generating the runtime-only projection.

    config = schema["runtime_projection"](config)

    app = validate_directory(app_dir)
    var = validate_directory(var_dir)

    require(
        app != var,
        "Application and data directories must differ",
    )

    if binary is None:

        binary = (
            app / "bin/fnos-fpk-gateway"
        )

    binary = Path(binary)

    arch = validate_binary(
        binary,
        architecture,
    )

    gateway = config["gateway"]

    socket = validate_socket_path(
        app,
        gateway["socket"],
    )

    logfile = var / "gateway.log"

    require(
        not logfile.is_symlink(),
        "Unsafe Gateway log path",
    )

    if logfile.exists():

        require(
            logfile.is_file(),
            "Gateway log path is not a regular file",
        )

    argv = [
        str(binary),
        *adapter_arguments(config),
        "--socket", str(socket),
        "--prefix", gateway["prefix"],
        "--title", config["application"]["title"],
        "--log-file", str(logfile),
        "--log-max-mib", "5",
        "--log-backups", "3",
    ]

    if config["logging"]["debug"]:

        argv.append("--debug")

    return {
        "appname": config["application"]["appname"],
        "adapter": config["upstream"]["adapter"],
        "architecture": arch,
        "mode": runtime_mode(config),
        "socket": str(socket),
        "logfile": str(logfile),
        "health_path": gateway["prefix"] + "/health",
        "argv": argv,
    }


def execute_plan(plan):

    require(
        os.geteuid() != 0,
        "Gateway must not run as root",
    )

    socket = Path(plan["socket"])

    require(
        not socket.exists()
        and not socket.is_symlink(),
        "Socket already exists; "
        "use lifecycle controller for recovery",
    )

    argv = plan["argv"]

    os.umask(0o077)

    os.execve(
        argv[0],
        argv,
        clean_environment(),
    )


def main():

    parser = argparse.ArgumentParser(
        description="Generic fnOS Gateway runtime adapter"
    )

    parser.add_argument(
        "command",
        choices=["plan", "run"],
    )

    parser.add_argument(
        "--config",
        required=True,
    )

    parser.add_argument(
        "--app-dir",
        default=os.environ.get("TRIM_APPDEST"),
    )

    parser.add_argument(
        "--var-dir",
        default=os.environ.get("TRIM_PKGVAR"),
    )

    parser.add_argument(
        "--binary",
    )

    args = parser.parse_args()

    require(
        bool(args.app_dir)
        and bool(args.var_dir),
        "Application and data directories required",
    )

    config = load_config(args.config)

    plan = build_launch_plan(
        config,
        args.app_dir,
        args.var_dir,
        args.binary,
    )

    if args.command == "plan":

        print(json.dumps(
            plan,
            ensure_ascii=False,
            indent=4,
        ))

        return

    execute_plan(plan)


if __name__ == "__main__":

    try:

        main()

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
    ) as exc:

        print(
            "[FAIL]", str(exc),
            file=sys.stderr,
        )

        sys.exit(1)
