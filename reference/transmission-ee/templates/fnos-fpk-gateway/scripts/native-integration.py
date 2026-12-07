#!/usr/bin/env python3

import argparse
import fcntl
import json
import os
import runpy
import shutil
import sys
import tempfile

from pathlib import Path

BASE = Path(__file__).resolve().parent

schema = runpy.run_path(
    str(BASE / "config-schema.py")
)

os.umask(0o077)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def build_ui(config, reference):

    schema["validate_config"](config)

    appname = config["application"]["appname"]
    title = config["application"]["title"]
    gateway = config["gateway"]

    require(
        type(reference) is dict,
        "Invalid native UI reference",
    )

    entries = reference.get(".url")

    require(
        type(entries) is dict,
        "Native UI .url container missing",
    )

    reference_name = "transmission-ee.Application"

    require(
        reference_name in entries,
        "Expected reference application entry missing",
    )

    entry = entries[reference_name]

    require(
        type(entry) is dict,
        "Invalid reference application entry",
    )

    require(
        entry.get("type") == "url",
        "Unsupported native UI entry type",
    )

    require(
        entry.get("gatewayPrefix") == "/app/transmission-ee",
        "Unexpected reference Gateway prefix",
    )

    require(
        entry.get("gatewaySocket") == "transmission-gateway.sock",
        "Unexpected reference Gateway socket",
    )

    control = entry.get("control")

    require(
        type(control) is dict
        and control.get("accessPerm") == "readonly",
        "Unexpected reference access control",
    )

    # Generate an independent application entry.
    # Never inherit another application's icon,
    # permissions, ports or other private fields.

    result = {
        "title": title,
        "type": "url",
        "protocol": "",
        "url": gateway["prefix"] + "/",
        "allUsers": False,
        "gatewayPrefix": gateway["prefix"],
        "gatewaySocket": gateway["socket"],
        "control": {
            "accessPerm": "readonly",
        },
    }

    return {
        ".url": {
            appname + ".Application": result,
        },
    }


INITIALIZE = r'''#!/usr/bin/env python3

import json
import os
import runpy
import sys
import tempfile

from pathlib import Path

os.umask(0o077)


def main():

    if os.geteuid() == 0:
        raise ValueError("Gateway initializer must not run as root")

    app = Path(os.environ["TRIM_APPDEST"]).resolve(strict=True)
    var = Path(os.environ["TRIM_PKGVAR"]).resolve(strict=True)

    if app == var:
        raise ValueError("Application and data directories must differ")

    schema = runpy.run_path(
        str(app / "bin/config-schema.py")
    )

    defaults = schema["load_config"](
        app / "gateway/defaults.json"
    )

    schema["validate_config"](defaults)

    if defaults["gateway"]["enabled"]:
        raise ValueError("Unsafe default Gateway configuration")

    directory = var / "config"

    if directory.is_symlink():
        raise ValueError("Unsafe configuration directory")

    directory.mkdir(mode=0o700, exist_ok=True)

    target = directory / "gateway.json"

    if target.is_symlink():
        raise ValueError("Unsafe Gateway configuration path")

    if target.exists():

        existing = schema["load_config"](target)
        schema["validate_config"](existing)

        if existing["application"]["appname"] != defaults["application"]["appname"]:
            raise ValueError("Existing configuration identity mismatch")

        print("[OK] Existing Gateway configuration preserved")
        return

    fd, temporary = tempfile.mkstemp(
        prefix=".gateway-init-",
        dir=directory,
    )

    try:

        with os.fdopen(fd, "w", encoding="utf-8") as f:

            json.dump(
                defaults,
                f,
                ensure_ascii=False,
                indent=4,
            )

            f.write("\n")
            f.flush()
            os.fsync(f.fileno())

        os.chmod(temporary, 0o600)

        # Atomic publication without replacing an
        # existing configuration.
        os.link(temporary, target)

        dfd = os.open(
            directory,
            os.O_RDONLY | os.O_DIRECTORY,
        )

        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)

    finally:

        if os.path.exists(temporary):
            os.unlink(temporary)

    print("[OK] Gateway configuration initialized")


if __name__ == "__main__":

    try:
        main()

    except (OSError, ValueError, KeyError, TypeError) as exc:

        print("[FAIL]", str(exc), file=sys.stderr)
        sys.exit(1)
'''


HOOK = r'''#!/bin/bash

set -euo pipefail

umask 077

APP="${TRIM_APPDEST:?}"
VAR="${TRIM_PKGVAR:?}"

unset LD_LIBRARY_PATH LD_PRELOAD

CONTROL="$APP/bin/gateway-control.py"

case "${1:-}" in

    init)
        exec python3 "$APP/bin/gateway-init.py"
        ;;

    start)
        python3 "$APP/bin/gateway-init.py"
        exec python3 "$CONTROL" start
        ;;

    stop|restart|status|health|plan)
        exec python3 "$CONTROL" "$1"
        ;;

    *)
        echo "Usage: $0 {init|start|stop|restart|status|health|plan}" >&2
        exit 2
        ;;

esac
'''


def write_file(path, content, mode):

    with path.open("x", encoding="utf-8") as f:
        f.write(content)
        f.flush()
        os.fsync(f.fileno())

    path.chmod(mode)


def generate(config, reference, output):

    ui = build_ui(config, reference)

    require(
        not config["gateway"]["enabled"],
        "Native scaffold requires disabled proxy",
    )

    output = Path(output).absolute()

    require(
        output.parent.is_dir(),
        "Output parent must exist",
    )

    output = output.parent.resolve() / output.name

    lockfd = os.open(
        output.parent,
        os.O_RDONLY | os.O_DIRECTORY,
    )

    try:

        fcntl.flock(lockfd, fcntl.LOCK_EX)

        require(
            not output.exists()
            and not output.is_symlink(),
            "Output already exists",
        )

        staging = Path(
            tempfile.mkdtemp(
                prefix=".gateway-native-",
                dir=output.parent,
            )
        )

        try:

            app = staging / "app"
            (app / "bin").mkdir(parents=True)
            (app / "ui").mkdir()

            write_file(
                app / "ui/config",
                json.dumps(
                    ui,
                    ensure_ascii=False,
                    indent=4,
                ) + "\n",
                0o644,
            )

            write_file(
                app / "bin/gateway-init.py",
                INITIALIZE,
                0o755,
            )

            write_file(
                app / "bin/gateway-hook",
                HOOK,
                0o755,
            )

            appname = config["application"]["appname"]

            write_file(
                staging / "native-integration.json",
                json.dumps({
                    "appname": appname,
                    "desktop_uidir": "ui",
                    "desktop_applaunchname":
                        appname + ".Application",
                    "gateway_prefix":
                        config["gateway"]["prefix"],
                    "gateway_socket":
                        config["gateway"]["socket"],
                    "state": "native-scaffold",
                    "runtime_ready": False,
                    "lifecycle_registration_required": True,
                    "wizard_registration_required": True,
                }, indent=4) + "\n",
                0o600,
            )

            require(
                not output.exists()
                and not output.is_symlink(),
                "Output appeared during generation",
            )

            staging.rename(output)

        finally:

            if staging.exists():
                shutil.rmtree(staging)

    finally:

        fcntl.flock(lockfd, fcntl.LOCK_UN)
        os.close(lockfd)

    return {
        "output": str(output),
        "state": "native-scaffold",
        "runtime_ready": False,
    }


def main():

    parser = argparse.ArgumentParser(
        description="fnOS native Gateway integration generator"
    )

    parser.add_argument("--config", required=True)
    parser.add_argument("--reference-ui", required=True)
    parser.add_argument("--output", required=True)

    args = parser.parse_args()

    result = generate(
        schema["load_config"](args.config),
        schema["load_config"](args.reference_ui),
        args.output,
    )

    print(json.dumps(result, indent=4))


if __name__ == "__main__":

    try:
        main()

    except (OSError, ValueError, KeyError, TypeError) as exc:

        print("[FAIL]", str(exc), file=sys.stderr)
        sys.exit(1)
