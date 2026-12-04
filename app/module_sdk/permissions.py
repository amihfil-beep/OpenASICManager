"""Module API permission checks (pure policy, no network/side effects).

A validated signature proves package origin, NOT runtime authority.
A module must be enabled and individually granted a declared scope,
and the invoking human must separately be authorized for mutations.
"""
from dataclasses import dataclass
import re

from module_sdk.manifest import validate_manifest


SCOPES = frozenset({
    "miners.read", "events.publish", "devices.read", "devices.control",
    "power.circuits.read", "power.circuits.switch",
    "cameras.read", "cameras.control",
    "valves.read", "valves.control",
})
MUTATING_SCOPES = frozenset({
    "devices.control", "power.circuits.switch",
    "cameras.control", "valves.control",
})
SLUG = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*\Z")


@dataclass(frozen=True)
class ModuleAuthorization:
    allowed: bool
    reason: str


def authorize_module_call(*, manifest, module_id, module_state,
                          granted_scopes, requested_scope,
                          authenticated_peer, authenticated_user=None,
                          user_is_admin=False, explicit_confirmation=False):
    """Default-deny. Never accepts browser-claimed module identity.

    authenticated_peer means the module service identity was verified by
    the OS/transport. This function does not perform that verification.
    """
    if not authenticated_peer:
        return ModuleAuthorization(False, "UNVERIFIED_MODULE_PEER")
    if type(module_state) is not str or module_state != "ENABLED":
        return ModuleAuthorization(False, "MODULE_NOT_ENABLED")
    try:
        checked = validate_manifest(manifest)
    except (ValueError, TypeError):
        return ModuleAuthorization(False, "INVALID_MANIFEST")
    if type(module_id) is not str or module_id != checked["id"]:
        return ModuleAuthorization(False, "MODULE_IDENTITY_MISMATCH")
    if type(requested_scope) is not str or requested_scope not in SCOPES:
        return ModuleAuthorization(False, "UNKNOWN_SCOPE")
    if (type(granted_scopes) not in (frozenset, set, tuple, list)
            or any(type(scope) is not str for scope in granted_scopes)
            or len(granted_scopes) > 20):
        return ModuleAuthorization(False, "INVALID_GRANTS")
    approved = frozenset(granted_scopes)
    declared = frozenset(checked["permissions"])
    if requested_scope not in declared:
        return ModuleAuthorization(False, "SCOPE_NOT_DECLARED")
    if requested_scope not in approved:
        return ModuleAuthorization(False, "SCOPE_NOT_GRANTED")
    if not approved.issubset(declared):
        return ModuleAuthorization(False, "INVALID_GRANTS")
    if requested_scope in MUTATING_SCOPES:
        if (type(authenticated_user) is not str
                or authenticated_user != "asicadmin"
                or user_is_admin is not True):
            return ModuleAuthorization(False, "HUMAN_NOT_AUTHORIZED")
        if explicit_confirmation is not True:
            return ModuleAuthorization(False, "CONFIRMATION_REQUIRED")
    return ModuleAuthorization(True, "AUTHORIZED")
