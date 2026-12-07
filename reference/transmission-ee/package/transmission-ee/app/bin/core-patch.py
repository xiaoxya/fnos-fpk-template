#!/usr/bin/env python3

"""Build and merge frozen ordinary Transmission settings changes.

This module is deliberately side-effect free.

It does not read or write configuration files, control services,
or authorize transactions.
"""

import copy
import json


class CorePatchError(ValueError):
    """Safe Core patch validation error."""


class CorePatchConflict(CorePatchError):
    """An authorized field changed after planning."""


# Explicit allowlist based on the existing manage-config.py.
#
# New fields must be reviewed before they can enter a
# public ordinary configuration patch.

STRING_FIELDS = {
    "rpc-bind-address",
    "rpc-url",
    "rpc-host-whitelist",
    "download-dir",
    "incomplete-dir",
}

BOOLEAN_FIELDS = {
    "rpc-enabled",
    "rpc-authentication-required",
    "rpc-whitelist-enabled",
    "rpc-host-whitelist-enabled",
    "anti-brute-force-enabled",
    "peer-port-random-on-start",
    "download-queue-enabled",
    "incomplete-dir-enabled",
    "port-forwarding-enabled",
}

INTEGER_FIELDS = {
    "rpc-port",
    "peer-port",
    "anti-brute-force-threshold",
    "message-level",
    "cache-size-mb",
    "peer-limit-global",
    "peer-limit-per-torrent",
    "download-queue-size",
    "upload-slots-per-torrent",
}

CREDENTIAL_FIELDS = {
    "rpc-username",
    "rpc-password",
}

ALLOWED_FIELDS = (
    STRING_FIELDS
    | BOOLEAN_FIELDS
    | INTEGER_FIELDS
)


def equivalent(first, second):

    # Distinguish boolean and integer JSON values.
    #
    # Python considers True == 1, but configuration
    # contracts should not treat them as identical.

    if type(first) is not type(second):
        return False

    return first == second


def validate_config(config):

    if not isinstance(config, dict):

        raise CorePatchError(
            "Invalid Core configuration"
        )

    if not all(
        isinstance(key, str)
        for key in config
    ):

        raise CorePatchError(
            "Invalid Core configuration keys"
        )


def validate_value(key, value):

    if key in STRING_FIELDS:

        valid = (
            type(value) is str
            and "\x00" not in value
        )

    elif key in BOOLEAN_FIELDS:

        valid = type(value) is bool

    elif key in INTEGER_FIELDS:

        valid = type(value) is int

    else:

        valid = False

    if not valid:

        raise CorePatchError(
            "Invalid ordinary Core field value"
        )


def changed_keys(old, new):

    validate_config(old)
    validate_config(new)

    return sorted(
        key
        for key in set(old) | set(new)
        if (
            key not in old
            or key not in new
            or not equivalent(
                old[key],
                new[key],
            )
        )
    )


def build_patch(old, new):

    changes = changed_keys(old, new)

    patch = {}
    excluded = []

    for key in changes:

        if key not in ALLOWED_FIELDS:

            excluded.append(key)
            continue

        before_exists = key in old
        after_exists = key in new

        # Current configuration operations do not delete
        # managed Core fields. Reject future deletion
        # semantics until they are explicitly reviewed.

        if not after_exists:

            raise CorePatchError(
                "Core field deletion is unsupported"
            )

        before = old.get(key)
        after = new[key]

        if before_exists:

            validate_value(key, before)

        validate_value(key, after)

        patch[key] = {
            "before_exists": before_exists,
            "before": copy.deepcopy(before),
            "after_exists": True,
            "after": copy.deepcopy(after),
        }

    validate_patch(patch)

    return {
        "patch": patch,
        "patch_complete": not excluded,
    }


def validate_patch(patch):

    if not isinstance(patch, dict):

        raise CorePatchError(
            "Invalid Core patch"
        )

    if len(patch) > len(ALLOWED_FIELDS):

        raise CorePatchError(
            "Too many Core patch fields"
        )

    required = {
        "before_exists",
        "before",
        "after_exists",
        "after",
    }

    for key, change in patch.items():

        if key not in ALLOWED_FIELDS:

            raise CorePatchError(
                "Forbidden Core patch field"
            )

        if (
            not isinstance(change, dict)
            or set(change) != required
        ):

            raise CorePatchError(
                "Invalid Core patch entry"
            )

        before_exists = change["before_exists"]
        after_exists = change["after_exists"]

        if (
            type(before_exists) is not bool
            or type(after_exists) is not bool
        ):

            raise CorePatchError(
                "Invalid Core field presence flag"
            )

        if not after_exists:

            raise CorePatchError(
                "Core field deletion is unsupported"
            )

        if before_exists:

            validate_value(
                key,
                change["before"],
            )

        elif change["before"] is not None:

            raise CorePatchError(
                "Invalid absent Core field"
            )

        validate_value(
            key,
            change["after"],
        )

        if (
            before_exists
            and equivalent(
                change["before"],
                change["after"],
            )
        ):

            raise CorePatchError(
                "Redundant Core patch entry"
            )

    return patch


def validate_plan_patch(plan):

    if not isinstance(plan, dict):

        raise CorePatchError(
            "Invalid Core plan"
        )

    if plan.get("patch_complete") is not True:

        raise CorePatchError(
            "Incomplete Core patch"
        )

    if plan.get("credentials_changed") is not False:

        raise CorePatchError(
            "Credential modification forbidden"
        )

    changes = plan.get("changed_keys")

    if (
        not isinstance(changes, list)
        or not all(
            isinstance(key, str)
            for key in changes
        )
        or len(changes) != len(set(changes))
    ):

        raise CorePatchError(
            "Invalid Core change list"
        )

    patch = validate_patch(
        plan.get("patch")
    )

    if set(changes) != set(patch):

        raise CorePatchError(
            "Core patch coverage mismatch"
        )

    if plan.get("changed") is not bool(patch):

        raise CorePatchError(
            "Invalid Core changed flag"
        )

    if plan.get("restart_required") is not bool(patch):

        raise CorePatchError(
            "Invalid Core restart flag"
        )

    return patch


def merge_patch(current, patch):

    """Apply authorized changes without overwriting unrelated fields.

    A changed field may still hold its authorized previous value
    or already hold the authorized target value.

    Any other value is a conflict and aborts the entire merge.
    """

    validate_config(current)
    validate_patch(patch)

    result = copy.deepcopy(current)

    for key, change in patch.items():

        exists = key in current

        already_applied = (
            exists
            and equivalent(
                current[key],
                change["after"],
            )
        )

        if already_applied:

            continue

        expected_exists = change["before_exists"]

        if exists != expected_exists:

            raise CorePatchConflict(
                "Core field presence changed: " + key
            )

        if (
            exists
            and not equivalent(
                current[key],
                change["before"],
            )
        ):

            raise CorePatchConflict(
                "Core field value changed: " + key
            )

        result[key] = copy.deepcopy(
            change["after"]
        )

    return result


def merge_plan(current, plan):

    patch = validate_plan_patch(plan)

    result = merge_patch(
        current,
        patch,
    )

    # The unified planner and Gateway target depend on these
    # ports even when the current request modifies other fields.

    for field, plan_key in (
        ("rpc-port", "rpc_port"),
        ("peer-port", "peer_port"),
    ):

        expected = plan.get(plan_key)

        if (
            type(expected) is not int
            or not 1024 <= expected <= 65535
            or not equivalent(
                result.get(field),
                expected,
            )
        ):

            raise CorePatchConflict(
                "Core port changed outside plan: "
                + field
            )

    if result["rpc-port"] == result["peer-port"]:

        raise CorePatchError(
            "Core ports must be different"
        )

    if result.get("rpc-authentication-required") is not True:

        raise CorePatchError(
            "RPC authentication must remain enabled"
        )

    # Do not allow the merged configuration to modify
    # credentials, including any existing password hash.

    for key in CREDENTIAL_FIELDS:

        if (
            (key in current) != (key in result)
            or not equivalent(
                current.get(key),
                result.get(key),
            )
        ):

            raise CorePatchError(
                "Core credentials changed"
            )

    return result
