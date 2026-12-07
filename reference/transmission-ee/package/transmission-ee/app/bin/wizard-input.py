#!/usr/bin/env python3

"""Isolate native configuration wizard input from install history."""

import os


PREFIX = "wizard_"
V2 = "wizard_v2_"


class WizardInputError(ValueError):
    """Safe configuration input validation error."""


CORE_DEFAULTS = {
    "wizard_rpc_port": "",
    "wizard_peer_port": "",
    "wizard_rpc_username": "",
    "wizard_rpc_password": "",
    "wizard_download_dir": "",
    "wizard_incomplete_dir": "",
    "wizard_incomplete_mode": "keep",
    "wizard_profile": "keep",
    "wizard_cache": "",
    "wizard_global_peers": "",
    "wizard_torrent_peers": "",
    "wizard_queue": "",
    "wizard_slots": "",
    "wizard_security": "keep",
}


GATEWAY_DEFAULTS = {
    "wizard_gateway_mode": "keep",
    "wizard_gateway_ip": "",
    "wizard_gateway_https_port": "",
    "wizard_gateway_http": "keep",
    "wizard_gateway_http_port": "",
    "wizard_gateway_domain_mode": "keep",
    "wizard_gateway_origins": "",
    "wizard_gateway_debug": "keep",
}


GROUPS = {
    "network": {
        "rpc_port": "wizard_rpc_port",
        "peer_port": "wizard_peer_port",
    },

    "account": {
        "rpc_username": "wizard_rpc_username",
        "new_password": "wizard_rpc_password",
    },

    "storage": {
        "download_dir": "wizard_download_dir",
        "incomplete_dir": "wizard_incomplete_dir",
        "incomplete_mode": "wizard_incomplete_mode",
    },

    "performance": {
        "profile": "wizard_profile",
        "cache": "wizard_cache",
        "global_peers": "wizard_global_peers",
        "torrent_peers": "wizard_torrent_peers",
        "queue": "wizard_queue",
        "slots": "wizard_slots",
    },

    "security": {
        "security": "wizard_security",
    },
}


ENUMS = {
    "wizard_incomplete_mode": {
        "keep", "auto", "custom", "disabled",
    },

    "wizard_profile": {
        "keep", "low", "balanced", "high", "custom",
    },

    "wizard_security": {
        "keep", "enabled", "disabled",
    },

    "wizard_gateway_mode": {
        "keep", "auto", "manual", "disable", "enable",
    },

    "wizard_gateway_http": {
        "keep", "enabled", "disabled",
    },

    "wizard_gateway_domain_mode": {
        "keep", "append", "replace", "clear",
    },

    "wizard_gateway_debug": {
        "keep", "enabled", "disabled",
    },
}


def read_value(source, name, default=""):

    value = source.get(name, default)

    if not isinstance(value, str):
        raise WizardInputError(
            "Invalid input type: " + name
        )

    if "\x00" in value:
        raise WizardInputError(
            "Invalid input content: " + name
        )

    # Password whitespace must not be changed.

    if name == V2 + "new_password":
        return value

    return value.strip()


def read_enum(source, name, allowed, default="keep"):

    value = read_value(
        source, name, default
    ) or default

    if value not in allowed:
        # Never include submitted values in errors.
        raise WizardInputError(
            "Invalid option: " + name
        )

    return value


def group_action(source, group):

    return read_enum(
        source,
        V2 + group + "_action",
        {"keep", "modify"},
    )


def clean_environment(source):

    return {
        key: value
        for key, value in source.items()
        if not key.startswith(PREFIX)
    }


def supported_v2_fields():

    fields = set()

    for group, mapping in GROUPS.items():

        fields.add(V2 + group + "_action")

        for name in mapping:
            fields.add(V2 + name)

    for target in GATEWAY_DEFAULTS:

        name = target.removeprefix(PREFIX)

        fields.add(V2 + name)

    return fields


def validate_field_names(source):

    allowed = supported_v2_fields()

    for name in source:

        if name.startswith(V2) and name not in allowed:

            raise WizardInputError(
                "Unsupported V2 wizard field"
            )


def adapt_core(source, result):

    for group, mapping in GROUPS.items():

        action = group_action(source, group)

        if action == "keep":
            continue

        for name, target in mapping.items():

            incoming = V2 + name

            default = CORE_DEFAULTS[target]

            if target in ENUMS:

                value = read_enum(
                    source,
                    incoming,
                    ENUMS[target],
                    default,
                )

            else:

                value = read_value(
                    source,
                    incoming,
                    default,
                )

            result[target] = value


def adapt_gateway(source, result):

    for target, default in GATEWAY_DEFAULTS.items():

        incoming = V2 + target.removeprefix(PREFIX)

        if target in ENUMS:

            value = read_enum(
                source,
                incoming,
                ENUMS[target],
                default,
            )

        else:

            value = read_value(
                source,
                incoming,
                default,
            )

        result[target] = value


def adapt_environment(source):

    """Build a fresh legacy-compatible configuration environment.

    Historical installation input is discarded completely.

    This function does not change os.environ, modify files,
    invoke subprocesses or control services.
    """

    validate_field_names(source)

    result = clean_environment(source)

    result.update(CORE_DEFAULTS)
    result.update(GATEWAY_DEFAULTS)

    adapt_core(source, result)
    adapt_gateway(source, result)

    return result


def current_environment():

    return adapt_environment(dict(os.environ))
