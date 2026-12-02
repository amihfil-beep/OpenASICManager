"""Worker-owned, fail-closed authorization policy for electrical operations.

Request fields are only a proposal. Neither peer UID, HTTP headers, nor any
browser-provided claim establishes permission to energize a power circuit.
The explicit dispatch interlock is NOT configurable in this release.
"""
from dataclasses import dataclass
import re


LABEL = re.compile(r"1\.(?:[1-9]|[12][0-9]|30)\Z")
_CONFIRMS = {"ON": "ВКЛЮЧИТЬ", "OFF": "ОТКЛЮЧИТЬ"}
_ALLOWED_FIELDS = frozenset(("device", "action", "confirmation"))


@dataclass(frozen=True)
class WorkerPolicyDecision:
    decision: str
    reason_codes: tuple[str, ...]
    authorized: bool = False
    dispatchable: bool = False
    electrical_command_sent: bool = False


def review_worker_proposal(proposal, *, peer_uid, expected_uid):
    """Review exactly one switch proposal, but NEVER grant execution.

    The web process UID can authorize IPC communication only; it cannot
    identify the human administrator. Full authorization must be verified
    independently by the eventual worker, using non-browser evidence.
    """
    if type(peer_uid) is not int or type(expected_uid) is not int:
        return WorkerPolicyDecision("BLOCKED", ("UNAUTHORIZED_PEER",))
    if peer_uid != expected_uid or peer_uid < 1:
        return WorkerPolicyDecision("BLOCKED", ("UNAUTHORIZED_PEER",))
    if type(proposal) is not dict or set(proposal) != _ALLOWED_FIELDS:
        return WorkerPolicyDecision("BLOCKED", ("INVALID_IPC_MESSAGE",))
    label, action, confirm = (
        proposal["device"], proposal["action"], proposal["confirmation"]
    )
    if (type(label) is not str or LABEL.fullmatch(label) is None
            or type(action) is not str or action not in _CONFIRMS
            or type(confirm) is not str
            or confirm != _CONFIRMS[action] + " ПИТАНИЕ " + label):
        return WorkerPolicyDecision("BLOCKED", ("INVALID_IPC_MESSAGE",))

    # Not accepted from the request: admin credential, device ID, observed
    # state, safety flags, maintenance window, privileges or replay token.
    # No independent authority or physical checks exist in the worker yet.
    return WorkerPolicyDecision(
        "BLOCKED",
        (
            "HUMAN_ADMIN_AUTHORIZATION_NOT_VERIFIED",
            "PHYSICAL_LINE_NOT_VERIFIED",
            "LIVE_DEVICE_STATE_NOT_VERIFIED",
            "DURABLE_EXECUTION_AUDIT_NOT_READY",
        ),
    )


__all__ = ("WorkerPolicyDecision", "review_worker_proposal")
