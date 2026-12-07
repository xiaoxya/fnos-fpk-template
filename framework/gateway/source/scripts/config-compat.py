#!/usr/bin/env python3

"""Read-only compatibility layer for Gateway schemas.

Schema v1 and Schema v2 share one validated runtime
projection. Persistent address metadata is never
discarded by this module.

No service control, network discovery or file writes
are performed here.
"""

import argparse
import copy
import json
import runpy
import sys

from pathlib import Path


BASE = Path(__file__).resolve().parent

# Load Schema v2 first and reuse its Schema v1
# dependency. Re-executing config-schema.py through
# runpy would create a different ConfigError class.

V2 = runpy.run_path(
    str(BASE / "config-schema-v2.py")
)

V1 = V2["V1"]

ConfigError = V1["ConfigError"]


def require(condition, message):

    if not condition:
        raise ConfigError(message)


def schema_version(document):

    require(
        type(document) is dict,
        "Configuration must be an object",
    )

    version = document.get("schema_version")

    require(
        type(version) is int
        and version in (1, 2),
        "Unsupported configuration schema",
    )

    return version


def validate_config(document):

    version = schema_version(document)

    if version == 1:

        V1["validate_config"](document)

    else:

        V2["validate_config"](document)

    return copy.deepcopy(document)


def load_config(path):

    document = V1["load_config"](path)

    return validate_config(document)


def runtime_projection(document):

    validated = validate_config(document)

    if validated["schema_version"] == 1:

        return validated

    return V2["runtime_projection"](
        validated
    )


def migration_preview(document):

    validated = validate_config(document)

    if validated["schema_version"] == 2:

        return validated

    migrated = V2["migrate_v1"](validated)

    require(
        runtime_projection(migrated)
        == runtime_projection(validated),
        "Migration changed runtime configuration",
    )

    return migrated


def runtime_mode(document):

    runtime = runtime_projection(document)

    return V1["runtime_mode"](runtime)


def effective_runtime(document):

    runtime = runtime_projection(document)

    gateway = runtime["gateway"]
    application = runtime["application"]

    common = {
        "mode": V1["runtime_mode"](runtime),
        "appname": application["appname"],
        "title": application["title"],
        "prefix": gateway["prefix"],
        "socket": gateway["socket"],
        "debug": runtime["logging"]["debug"],
    }

    if not gateway["enabled"]:

        return common

    return {
        **common,
        "allow_http": gateway["allow_http"],
        "public_origins": sorted(
            gateway["public_origins"]
        ),
        "upstream": runtime["upstream"],
        "authentication": runtime["authentication"],
    }


def restart_required(before, after):

    return (
        effective_runtime(before)
        != effective_runtime(after)
    )


def migration_plan(document):

    source = validate_config(document)

    target = migration_preview(source)

    changed = source != target

    restart = restart_required(
        source,
        target,
    )

    require(
        not restart,
        "Unsafe metadata-only migration",
    )

    return {
        "source_version": source["schema_version"],
        "target_version": target["schema_version"],
        "migration_required": changed,
        "write_required": changed,
        "restart_required": False,
        "transaction": (
            "write-only" if changed else "noop"
        ),
        "target": target,
    }


def main():

    parser = argparse.ArgumentParser(
        description="Gateway dual-schema reader"
    )

    parser.add_argument(
        "operation",
        choices=(
            "validate",
            "runtime-projection",
            "migration-preview",
            "migration-plan",
            "runtime-mode",
        ),
    )

    parser.add_argument("config")

    args = parser.parse_args()

    document = load_config(args.config)

    if args.operation == "validate":

        result = {
            "valid": True,
            "schema_version": schema_version(
                document
            ),
            "appname": document[
                "application"
            ]["appname"],
            "mode": runtime_mode(document),
        }

    elif args.operation == "runtime-projection":

        result = runtime_projection(document)

    elif args.operation == "migration-preview":

        result = migration_preview(document)

    elif args.operation == "migration-plan":

        result = migration_plan(document)

    else:

        result = {
            "mode": runtime_mode(document)
        }

    print(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=4,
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
        AttributeError,
    ) as exc:

        # Do not emit the configuration contents
        # when validation fails.

        print(
            "[FAIL] Configuration compatibility:",
            type(exc).__name__,
            file=sys.stderr,
        )

        sys.exit(1)
