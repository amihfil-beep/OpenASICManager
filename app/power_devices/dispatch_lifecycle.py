"""Pure power dispatch lifecycle state machine; NO electrical operations.

This reducer models durable events emitted by a future independent executor.
It cannot connect to Tuya, grant permission, write the audit database, or
send/retry a command. An interrupted or uncertain send is terminal UNKNOWN;
never convert an ACK into proof of physical relay contact state.
"""
from dataclasses import dataclass

_STEPS = frozenset(("PREPARED", "SEND_STARTED", "RESULT_REPORTED"))
_OUTCOMES = frozenset((
    "REJECTED", "UNKNOWN", "REPORTED_TARGET", "REPORTED_MISMATCH",
))


class DispatchLifecycleError(ValueError):
    """Invalid or unsafe electrical dispatch lifecycle."""


@dataclass(frozen=True)
class DispatchLifecycle:
    state: str
    safe_to_retry: bool = False
    electrical_command_sent: bool | None = None
    relay_contact_verified: bool = False


def review_dispatch_events(events):
    """Reduce an immutable, ordered attempt's event rows, fail closed.

    Each event must contain exactly phase and outcome, with outcome None
    unless phase is RESULT_REPORTED. This is separate from the SQL interlock.
    """
    if type(events) is not list:
        raise DispatchLifecycleError("Invalid dispatch event stream")
    if len(events) == 0:
        return DispatchLifecycle("NOT_STARTED", safe_to_retry=False,
                                 electrical_command_sent=False)
    if len(events) > 3:
        raise DispatchLifecycleError("Dispatch event count exceeded")
    phases = []
    for row in events:
        if type(row) is not dict or set(row) != {"phase", "outcome"}:
            raise DispatchLifecycleError("Malformed dispatch event")
        phase = row["phase"]
        outcome = row["outcome"]
        if type(phase) is not str or phase not in _STEPS:
            raise DispatchLifecycleError("Unknown dispatch phase")
        if phase != "RESULT_REPORTED" and outcome is not None:
            raise DispatchLifecycleError("Unexpected dispatch result")
        if phase == "RESULT_REPORTED" and (
            type(outcome) is not str or outcome not in _OUTCOMES
        ):
            raise DispatchLifecycleError("Invalid dispatch result")
        phases.append(phase)
    if phases == ["PREPARED"]:
        return DispatchLifecycle(
            "NOT_SENT", safe_to_retry=False, electrical_command_sent=False,
        )
    if phases == ["PREPARED", "SEND_STARTED"]:
        # On restart, the kernel may have delivered the request just before
        # a process crash. No automatic replay, even after long downtime.
        return DispatchLifecycle("UNKNOWN", electrical_command_sent=None)
    if phases == ["PREPARED", "SEND_STARTED", "RESULT_REPORTED"]:
        result = events[2]["outcome"]
        if result == "REJECTED":
            # A rejection is not proof the relay was unaffected.
            return DispatchLifecycle("REJECTED", electrical_command_sent=None)
        return DispatchLifecycle(result, electrical_command_sent=None)
    raise DispatchLifecycleError("Out-of-order dispatch lifecycle")


def describe_off_on_recovery(*, off_events, on_events=None):
    """Report one supervised test attempt without ever scheduling a retry."""
    off = review_dispatch_events(off_events)
    on = None if on_events is None else review_dispatch_events(on_events)
    if on is not None and off.state == "NOT_STARTED":
        raise DispatchLifecycleError("Cannot review ON without an OFF attempt")
    if off.state in ("UNKNOWN", "REPORTED_MISMATCH", "REJECTED"):
        return {
            "off_state": off.state,
            "on_state": None if on is None else on.state,
            "next_step": "REQUIRE_OPERATOR_RECONCILIATION",
            "automatic_retries": 0,
            "electrical_control_available": False,
        }
    if on is not None and on.state in (
        "UNKNOWN", "REPORTED_MISMATCH", "REJECTED",
    ):
        step = "REQUIRE_OPERATOR_RECONCILIATION"
    elif on is not None and on.state == "REPORTED_TARGET":
        step = "VERIFY_MINER_RECOVERY_INDEPENDENTLY"
    elif off.state == "REPORTED_TARGET":
        step = "REQUIRE_NEW_INDEPENDENT_ON_AUTHORIZATION"
    else:
        step = "COMPLETE_PRECONDITIONS"
    return {
        "off_state": off.state,
        "on_state": None if on is None else on.state,
        "next_step": step,
        "automatic_retries": 0,
        "electrical_control_available": False,
    }


__all__ = (
    "DispatchLifecycle", "DispatchLifecycleError",
    "review_dispatch_events", "describe_off_on_recovery",
)
