#!/usr/bin/env python3

"""Bind configuration confirmation to an actual planner result.

The caller must hold lifecycle.lock during preview or authorization.

This module does not start or stop services, execute transactions,
or expose an HTTP endpoint.
"""

import hashlib
import json
import runpy

from pathlib import Path


BASE = Path(__file__).resolve().parent

CONFIRMATION = runpy.run_path(
    str(BASE / "config-confirmation.py")
)

ADAPTER = runpy.run_path(
    str(BASE / "wizard-input.py")
)

Store = CONFIRMATION["ConfirmationStore"]
ConfirmationError = CONFIRMATION["ConfirmationError"]

configuration_digest = CONFIRMATION["configuration_digest"]
request_digest = CONFIRMATION["request_digest"]


class AuthorizationError(ValueError):
    """Safe authorization failure."""


CREDENTIAL_FIELDS = {
    "wizard_rpc_username",
    "wizard_rpc_password",
}


ORDINARY_FIELDS = (
    set(ADAPTER["CORE_DEFAULTS"])
    | set(ADAPTER["GATEWAY_DEFAULTS"])
) - CREDENTIAL_FIELDS


TRANSACTION_TYPES = {
    "noop",
    "write-only",
    "gateway-only",
    "full",
}


def canonical_digest(value):

    content = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")

    return hashlib.sha256(
        content
    ).hexdigest()


def normalize_request(source):

    adapted = ADAPTER[
        "adapt_environment"
    ](source)

    for name in CREDENTIAL_FIELDS:

        if adapted.get(name):

            raise AuthorizationError(
                "账户凭据修改必须使用独立管理入口"
            )

    return {
        name: adapted[name]
        for name in sorted(ORDINARY_FIELDS)
    }


def normalize_gateway_request(value):

    # Reuse the canonical Schema v2 planner's request
    # validation rather than duplicating its schema.

    if type(value) is not dict:

        raise AuthorizationError(
            "Invalid structured Gateway request"
        )

    engine = runpy.run_path(
        str(BASE / "gateway-settings-v2.py")
    )

    try:

        return engine["normalize_request"](value)

    except (ValueError, TypeError, KeyError):

        raise AuthorizationError(
            "Invalid structured Gateway request"
        ) from None


def normalize_combined_request(source, gateway_request=None):

    ordinary = normalize_request(source)

    if gateway_request is None:

        return ordinary

    structured = normalize_gateway_request(
        gateway_request
    )

    # Reject simultaneous active old and new Gateway
    # fields after native input adaptation.

    defaults = ADAPTER["GATEWAY_DEFAULTS"]

    for key, default in defaults.items():

        if ordinary.get(key, default) != default:

            raise AuthorizationError(
                "Mixed legacy and structured Gateway input"
            )

    return {
        **ordinary,
        "gateway_request": structured,
    }


def validate_plan(plan):

    if not isinstance(plan, dict):

        raise AuthorizationError(
            "Invalid configuration plan"
        )

    kind = plan.get("transaction")

    if kind not in TRANSACTION_TYPES:

        raise AuthorizationError(
            "Invalid transaction type"
        )

    core = plan.get("core")

    if not isinstance(core, dict):

        raise AuthorizationError(
            "Missing core plan"
        )

    changed = core.get("changed_keys")

    if (
        not isinstance(changed, list)
        or not all(
            isinstance(key, str)
            for key in changed
        )
    ):

        raise AuthorizationError(
            "Invalid core change list"
        )

    if (
        core.get("credentials_changed")
        or "rpc-password" in changed
        or "rpc-username" in changed
    ):

        raise AuthorizationError(
            "Credential modification rejected"
        )

    actions = plan.get("actions")

    expected = {
        "write_core",
        "write_gateway",
        "restart_core",
        "restart_gateway",
    }

    if (
        not isinstance(actions, dict)
        or set(actions) != expected
        or any(
            type(value) is not bool
            for value in actions.values()
        )
    ):

        raise AuthorizationError(
            "Invalid transaction actions"
        )

    if kind == "noop" and (
        changed or any(actions.values())
    ):

        raise AuthorizationError(
            "Inconsistent noop plan"
        )

    if kind != "noop" and not any(
        actions.values()
    ):

        raise AuthorizationError(
            "Empty modification plan"
        )

    return plan


def plan_digest(plan):

    validate_plan(plan)

    return canonical_digest(plan)


def authorization_digest(request, plan):

    return request_digest({
        "request_sha256": canonical_digest(request),
        "plan_sha256": plan_digest(plan),
    })


def public_plan(plan):

    validate_plan(plan)

    # Expose transaction metadata only.
    # Do not return complete configuration files.

    return {
        "transaction": plan["transaction"],
        "core_changed_keys": list(
            plan["core"]["changed_keys"]
        ),
        "actions": dict(plan["actions"]),
    }


class ConfigurationAuthorization:

    def __init__(self, root, planner, clock=None):

        self.root = Path(root).resolve()

        self.planner = planner

        self.store = Store(
            self.root,
            clock=clock,
        )

    def evaluate(self, source, gateway_request=None):

        request = normalize_combined_request(
            source,
            gateway_request,
        )

        before = configuration_digest(
            self.root
        )

        # The planner receives ordinary fields only.
        # It must run with a controlled platform environment.

        plan = validate_plan(
            self.planner(dict(request))
        )

        after = configuration_digest(
            self.root
        )

        if before != after:

            raise AuthorizationError(
                "Configuration changed during planning"
            )

        digest = authorization_digest(
            request,
            plan,
        )

        return request, plan, digest, after

    def preview(self, source, gateway_request=None):

        request, plan, digest, state = (
            self.evaluate(source, gateway_request)
        )

        result = public_plan(plan)

        if gateway_request is not None:

            gateway = plan["gateway"]

            result["gateway"] = {
                "source_version": gateway["source_version"],
                "target_version": gateway["target_version"],
                "migration_required": gateway["migration_required"],
                "changed_fields": list(
                    gateway["changed_fields"]
                ),
                "origin_changes": {
                    "added": list(
                        gateway["origin_changes"]["added"]
                    ),
                    "removed": list(
                        gateway["origin_changes"]["removed"]
                    ),
                },
                "write_required": gateway["write_required"],
                "restart_required": gateway["restart_required"],
            }

        result["confirmation_required"] = (
            plan["transaction"] != "noop"
        )

        result["plan_digest"] = plan_digest(plan)

        if plan["transaction"] == "noop":

            result["confirmation"] = None

            return result

        result["confirmation"] = (
            self.store.issue(digest, state)
        )

        return result

    def authorize(
        self,
        source,
        token=None,
        gateway_request=None,
    ):

        request, plan, digest, state = (
            self.evaluate(source, gateway_request)
        )

        if plan["transaction"] == "noop":

            return plan

        if not token:

            raise AuthorizationError(
                "配置变更需要有效的一次性确认凭证"
            )

        self.store.consume(
            token,
            digest,
            state,
        )

        # The caller must execute this exact plan,
        # under the same lifecycle lock.
        #
        # Do not independently re-plan the target
        # after consuming the confirmation.

        return plan
