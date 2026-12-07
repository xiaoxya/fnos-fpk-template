#!/usr/bin/env python3

import argparse
import runpy
import ipaddress
import json
import os
import re
import shutil
import sys
import tempfile

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

schema = runpy.run_path(
    str(ROOT / "scripts/config-schema.py")
)

validate_config = schema["validate_config"]
expected_socket = schema["expected_socket"]
load_config = schema["load_config"]

APPNAME_RE = re.compile(
    r"[a-zA-Z0-9][a-zA-Z0-9._-]{1,63}"
)

os.umask(0o077)


def read_manifest(package):

    path = Path(package) / "manifest"

    if not path.is_file():
        raise ValueError("FPK manifest not found")

    values = {}

    for line in path.read_text(
        encoding="utf-8"
    ).splitlines():

        line = line.strip()

        if not line or line.startswith("#"):
            continue

        if "=" not in line:
            continue

        key, value = line.split("=", 1)

        key = key.strip()
        value = value.strip()

        if (
            len(value) >= 2
            and value[0] in ("'", '"')
            and value[-1] == value[0]
        ):
            value = value[1:-1]

        if key in values:
            raise ValueError(
                "Duplicate manifest field: " + key
            )

        values[key] = value

    return values


def validate_appname(value):

    if not APPNAME_RE.fullmatch(value):
        raise ValueError("Invalid application name")

    return value


def validate_title(value):

    if not 1 <= len(value) <= 128:
        raise ValueError("Invalid application title")

    if any(ord(c) < 32 for c in value):
        raise ValueError("Invalid title characters")

    return value


def validate_port(value):

    if type(value) is not int:
        raise ValueError("Invalid upstream port")

    if not 1 <= value <= 65535:
        raise ValueError("Invalid upstream port")

    return value


def validate_entry(value):

    if not value.startswith("/"):
        raise ValueError("Entry must be an absolute path")

    if value.startswith("//"):
        raise ValueError("Invalid entry path")

    if any(c in value for c in "\\?#%"):
        raise ValueError("Invalid entry path characters")

    if any(ord(c) <= 32 for c in value):
        raise ValueError("Invalid entry path characters")

    if any(
        part in (".", "..")
        for part in value.split("/")
    ):
        raise ValueError("Invalid entry path segment")

    return value


def inspect_package(package):

    package = Path(package).resolve()

    manifest = read_manifest(package)

    appname = validate_appname(
        manifest.get("appname", "")
    )

    components = {}

    for name in (
        "app",
        "app/bin",
        "app/ui",
        "app/ui/config",
        "cmd/main",
        "cmd/install_callback",
        "cmd/config_init",
        "cmd/config_callback",
        "wizard/install",
        "wizard/config",
    ):

        components[name] = (
            package / name
        ).exists()

    return {
        "package": str(package),
        "appname": appname,
        "version": manifest.get("version", ""),
        "platform": manifest.get("platform", ""),
        "desktop_uidir": manifest.get(
            "desktop_uidir", ""
        ),
        "desktop_applaunchname": manifest.get(
            "desktop_applaunchname", ""
        ),
        "gateway_detected": (
            package
            / "app/bin/fnos-fpk-gateway"
        ).is_file(),
        "components": components,
    }


def build_config(
    appname,
    title,
    port,
    entry="/",
    adapter="generic",
):

    appname = validate_appname(appname)
    title = validate_title(title)
    port = validate_port(port)
    entry = validate_entry(entry)

    if adapter not in (
        "generic", "transmission"
    ):
        raise ValueError("Unsupported adapter")

    if adapter == "transmission":

        if entry != "/transmission/web/":
            raise ValueError(
                "Invalid Transmission entry path"
            )

        auth = "basic-session"

    else:

        auth = "none"

    config = {
        "schema_version": 1,
        "application": {
            "appname": appname,
            "title": title,
        },
        "gateway": {
            "enabled": False,
            "prefix": "/app/" + appname,
            "socket": expected_socket(appname, adapter),
            "public_origins": [],
            "allow_http": False,
        },
        "upstream": {
            "host": "127.0.0.1",
            "port": port,
            "entry": entry,
            "adapter": adapter,
        },
        "authentication": {
            "mode": auth,
            "session_lifetime_seconds": 28800,
            "session_idle_seconds": 1800,
            "max_sessions": 128,
        },
        "logging": {
            "debug": False,
        },
    }

    return validate_config(config)


def build_plan(package, config):

    validate_config(config)

    report = inspect_package(package)

    appname = config["application"]["appname"]

    if report["appname"] != appname:
        raise ValueError(
            "Configuration application identity mismatch"
        )

    return {
        "package": report,
        "configuration": config,
        "initial_mode": "setup",
        "planned_components": [
            "Gateway Engine",
            "Network Discovery",
            "Gateway Configuration",
            "Native Wizard Templates",
            "Diagnostic Logging",
            "Application Lifecycle Adapter",
        ],
        "requires_adapter_review": True,
        "requires_authentication_review": True,
        "modifies_existing_package": False,
    }


def write_json(path, data):

    path = Path(path)

    with path.open(
        "x",
        encoding="utf-8",
    ) as f:

        json.dump(
            data,
            f,
            ensure_ascii=False,
            indent=4,
        )

        f.write("\n")

        f.flush()
        os.fsync(f.fileno())

    path.chmod(0o600)


def generate_bundle(output, config):

    validate_config(config)

    output = Path(output).absolute()

    if output.exists() or output.is_symlink():
        raise FileExistsError(
            "Output already exists: " + str(output)
        )

    if not output.parent.is_dir():
        raise ValueError(
            "Output parent directory does not exist"
        )

    staging = Path(
        tempfile.mkdtemp(
            prefix=".gateway-generate-",
            dir=output.parent,
        )
    )

    try:

        write_json(
            staging / "gateway.json",
            config,
        )

        templates = ROOT / "templates"

        for name in (
            "network-discovery.py",
            "wizard-install.json",
            "wizard-config.json",
        ):

            shutil.copyfile(
                templates / name,
                staging / name,
            )

        # A generated generic bundle is disabled
        # until its application adapter is reviewed.

        install_wizard = (
            staging / "wizard-install.json"
        )

        step = json.loads(
            install_wizard.read_text()
        )

        for item in step["items"]:

            if item["field"] == "wizard_gateway_mode":
                item["initValue"] = "skip"

        install_wizard.write_text(
            json.dumps(
                step,
                ensure_ascii=False,
                indent=4,
            ) + "\n",
            encoding="utf-8",
        )

        (staging / "network-discovery.py").chmod(0o755)

        for name in (
            "wizard-install.json",
            "wizard-config.json",
        ):
            (staging / name).chmod(0o600)

        write_json(
            staging / "integration.json",
            {
                "template_version": (
                    ROOT / "TEMPLATE_VERSION"
                ).read_text().strip(),
                "engine_version": (
                    ROOT / "VERSION"
                ).read_text().strip(),
                "appname": config["application"]["appname"],
                "adapter": config["upstream"]["adapter"],
                "state": "scaffold",
                "runtime_ready": False,
                "authentication_review_required": True,
                "lifecycle_adapter_required": True,
            },
        )

        (staging / "README.txt").write_text(
            "fnOS FPK Gateway integration scaffold\n\n"
            "This directory contains generated configuration "
            "and reusable templates.\n"
            "It does not contain a complete runtime adapter.\n"
            "Gateway proxy mode is disabled by default.\n"
            "Review authentication, routing, UI integration "
            "and lifecycle handling before deployment.\n",
            encoding="utf-8",
        )

        if output.exists() or output.is_symlink():
            raise FileExistsError(
                "Output appeared during generation"
            )

        staging.rename(output)

    finally:

        if staging.exists():
            shutil.rmtree(staging)

    return {
        "output": str(output),
        "state": "scaffold",
        "runtime_ready": False,
    }


def print_json(data):

    print(json.dumps(
        data,
        ensure_ascii=False,
        indent=4,
    ))


def configuration_arguments(parser):

    parser.add_argument(
        "--title",
        required=True,
    )

    parser.add_argument(
        "--port",
        type=int,
        required=True,
    )

    parser.add_argument(
        "--entry",
        default="/",
    )

    parser.add_argument(
        "--adapter",
        choices=[
            "generic",
            "transmission",
        ],
        default="generic",
    )


def main():

    if len(sys.argv) > 1 and sys.argv[1] in (
        "integrate",
        "verify-integration",
        "remove",
    ):

        manager = runpy.run_path(
            str(ROOT / "scripts/package-integration.py")
        )

        manager["main"](sys.argv[1:])

        return


    parser = argparse.ArgumentParser(
        description="fnOS FPK Gateway Integration Tool",
        epilog=(
            "Additional commands: integrate, "
            "verify-integration, remove. "
            "Use COMMAND --help for details."
        )
    )

    sub = parser.add_subparsers(
        dest="command",
        required=True,
    )

    validate = sub.add_parser("validate")

    validate.add_argument("config")

    inspect = sub.add_parser("inspect")

    inspect.add_argument("package")

    plan = sub.add_parser("plan")

    plan.add_argument("package")

    configuration_arguments(plan)

    generate = sub.add_parser("generate")

    generate.add_argument(
        "--appname",
        required=True,
    )

    generate.add_argument(
        "--output",
        required=True,
    )

    configuration_arguments(generate)

    args = parser.parse_args()

    if args.command == "validate":

        data = validate_config(
            load_config(args.config)
        )

        print_json({
            "valid": True,
            "schema_version": data["schema_version"],
            "appname": data["application"]["appname"],
            "adapter": data["upstream"]["adapter"],
            "mode": schema["runtime_mode"](data),
        })

        return

    if args.command == "inspect":

        print_json(
            inspect_package(args.package)
        )

        return

    if args.command == "plan":

        report = inspect_package(
            args.package
        )

        config = build_config(
            report["appname"],
            args.title,
            args.port,
            args.entry,
            args.adapter,
        )

        print_json(
            build_plan(
                args.package,
                config,
            )
        )

        return

    config = build_config(
        args.appname,
        args.title,
        args.port,
        args.entry,
        args.adapter,
    )

    print_json(
        generate_bundle(
            args.output,
            config,
        )
    )


if __name__ == "__main__":

    try:

        main()

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
    ) as exc:

        print(
            "[FAIL]", str(exc),
            file=sys.stderr,
        )

        sys.exit(1)
