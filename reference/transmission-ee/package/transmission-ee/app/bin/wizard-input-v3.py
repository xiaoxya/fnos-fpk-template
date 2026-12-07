#!/usr/bin/env python3

"""Translate explicit native wizard actions to Worker JSON.

This adapter never writes persistent configuration,
issues confirmation tokens or executes transactions.
"""

import json
import os
import re
import runpy
import sys

from pathlib import Path


BASE = Path(__file__).resolve().parent

PREFIX = "wizard_v3_gateway_"

MAX_VALUE_SIZE = 8192

DEFAULTS = {
    "migration": "keep",
    "service": "keep",
    "address_action": "keep",
    "host": "",
    "https_action": "keep",
    "https_port": "",
    "http_port_action": "keep",
    "http_port": "",
    "http_policy": "keep",
    "custom_action": "keep",
    "custom_origins": "",
    "debug": "keep",
}

ACTIONS = {
    "migration": {
        "keep", "migrate",
    },
    "service": {
        "keep", "enable", "disable",
    },
    "address_action": {
        "keep", "auto", "manual",
    },
    "https_action": {
        "keep", "modify",
    },
    "http_port_action": {
        "keep", "modify",
    },
    "http_policy": {
        "keep", "enable", "disable",
    },
    "custom_action": {
        "keep", "append", "replace", "clear",
    },
    "debug": {
        "keep", "enable", "disable",
    },
}


class WizardInputError(ValueError):
    """Safe native wizard validation error."""


def require(condition, message):

    if not condition:

        raise WizardInputError(message)


def supported_fields():

    return {
        PREFIX + name
        for name in DEFAULTS
    }


def read_value(value):

    require(
        type(value) is str,
        "Invalid wizard input type",
    )

    require(
        len(value) <= MAX_VALUE_SIZE
        and "\x00" not in value,
        "Invalid wizard input value",
    )

    return value.strip()


def read_port(value):

    value = read_value(value)

    require(
        re.fullmatch(
            r"[0-9]{1,5}",
            value,
        ) is not None,
        "Invalid management port",
    )

    port = int(value)

    require(
        1 <= port <= 65535,
        "Management port out of range",
    )

    return port


def read_actions(source):

    require(
        type(source) is dict,
        "Wizard source must be an object",
    )

    allowed = supported_fields()

    for key in source:

        require(
            type(key) is str,
            "Invalid wizard field name",
        )

        if key.startswith("wizard_v3_"):

            require(
                key in allowed,
                "Unknown Wizard V3 field",
            )

    result = dict(DEFAULTS)

    # Validate all action selectors. Input values
    # are read later, only when their action is active.

    for name, options in ACTIONS.items():

        value = read_value(
            source.get(
                PREFIX + name,
                DEFAULTS[name],
            )
        )

        require(
            value in options,
            "Invalid wizard action: " + name,
        )

        result[name] = value

    return result


def reject_legacy_gateway_mix(source):

    legacy = runpy.run_path(
        str(BASE / "wizard-input.py")
    )

    adapted = legacy["adapt_environment"](
        source
    )

    for name, default in (
        legacy["GATEWAY_DEFAULTS"].items()
    ):

        require(
            adapted.get(name, default) == default,
            "Mixed legacy and Wizard V3 Gateway input",
        )


def build_gateway_request(
    source,
    discover=None,
):

    actions = read_actions(source)

    reject_legacy_gateway_mix(source)

    request = {}

    def active_value(name):

        return source.get(
            PREFIX + name,
            DEFAULTS[name],
        )

    if actions["migration"] == "migrate":

        request["migrate"] = True

    if actions["service"] != "keep":

        request["service"] = (
            actions["service"]
        )

    address = actions["address_action"]

    if address == "manual":

        host = read_value(
            active_value("host")
        )

        require(
            bool(host),
            "Manual NAS address required",
        )

        request["lan"] = {
            "mode": "manual",
            "host": host,
        }

    elif address == "auto":

        # Do not reuse a historical manually
        # submitted address for automatic discovery.

        require(
            callable(discover),
            "Trusted NAS discovery unavailable",
        )

        try:

            host = read_value(
                discover()
            )

        except (
            OSError,
            ValueError,
            TypeError,
        ):

            raise WizardInputError(
                "NAS address discovery failed"
            ) from None

        require(
            bool(host),
            "NAS address discovery returned no address",
        )

        request["lan"] = {
            "mode": "auto",
            "host": host,
        }

    if actions["https_action"] == "modify":

        request["https_port"] = read_port(
            active_value("https_port")
        )

    if actions["http_port_action"] == "modify":

        request["http_port"] = read_port(
            active_value("http_port")
        )

    if actions["http_policy"] != "keep":

        request["allow_http"] = (
            actions["http_policy"] == "enable"
        )

    custom = actions["custom_action"]

    if custom in ("append", "replace"):

        raw = read_value(
            active_value("custom_origins")
        )

        origins = [
            value.strip()
            for value in re.split(
                r"[\r\n,]+",
                raw,
            )
            if value.strip()
        ]

        require(
            bool(origins),
            "Custom HTTPS origins required",
        )

        request["custom"] = {
            "action": custom,
            "origins": origins,
        }

    elif custom == "clear":

        # Ignore residual text from a previous
        # append or replace submission.

        request["custom"] = {
            "action": "clear",
            "origins": [],
        }

    if actions["debug"] != "keep":

        request["debug"] = (
            actions["debug"] == "enable"
        )

    # Canonical validation remains in the existing
    # Schema v2 engine, not a second implementation.

    engine = runpy.run_path(
        str(BASE / "gateway-settings-v2.py")
    )

    try:

        return engine[
            "normalize_request"
        ](request)

    except (
        ValueError,
        TypeError,
        KeyError,
    ):

        raise WizardInputError(
            "Invalid structured Gateway configuration"
        ) from None


def build_preview(source, discover=None):

    gateway_request = build_gateway_request(
        source,
        discover=discover,
    )

    worker = runpy.run_path(
        str(BASE / "config-worker.py")
    )

    allowed = {
        name
        for name in worker[
            "native_fields"
        ](BASE)
        if not name.startswith(
            "wizard_v2_gateway_"
        )
    }

    # Only existing Core configuration fields are
    # forwarded. Installation history and credentials
    # must never be forwarded to the Worker.

    core = {
        key: value
        for key, value in source.items()
        if key in allowed
    }

    document = {
        "operation": "preview",
        "request": core,
        "gateway_request": gateway_request,
    }

    worker["validate_request"](
        document,
        worker["native_fields"](BASE),
    )

    return document


def main():

    require(
        sys.argv[1:] == ["preview"],
        "Unsupported wizard operation",
    )

    # No live automatic discovery is enabled in
    # this standalone development CLI.

    result = build_preview(
        dict(os.environ)
    )

    print(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=4,
            allow_nan=False,
        )
    )


if __name__ == "__main__":

    try:

        main()

    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
    ):

        print(
            "[FAIL] Wizard input validation failed",
            file=sys.stderr,
        )

        sys.exit(1)
