"""Offline-only power switching workflow simulator.

Not an electrical executor: no outbound networking, HTTP client, Tuya credential or
device ID, worker, background queue or dispatch integration. This is a
deterministic test harness to exercise decision/result transitions.
"""
from dataclasses import dataclass

from power_devices.control_audit import record_control_review
from power_devices.control_protocol import encode_boolean_switch_command
from power_devices.audit_store.simulation_events import append_simulation_event


_ALLOWED_SCENARIOS = frozenset((
    "confirmed", "rejected", "timeout", "unchanged", "read_error",
))


@dataclass(frozen=True)
class SimulatedOutcome:
    decision: str
    outcome: str
    audit_record_id: int
    audit_persisted: bool
    simulated_command_attempts: int
    electrical_command_sent: bool = False
    dispatchable: bool = False


def simulate_power_workflow(path, intent, evidence, *, now, scenario):
    """Persist preflight first; exercise exactly one mock switch attempt.

    Even REVIEW_ONLY is not authority for a real operation. Outcomes exist
    solely in memory: they must never be shown as actual hardware results.
    """
    if type(scenario) is not str or scenario not in _ALLOWED_SCENARIOS:
        raise ValueError("Invalid simulation scenario")

    # Fail-closed: a DB failure aborts before any mock activity.
    review = record_control_review(path, intent, evidence, now=now)
    record_id = review["audit_record_id"]
    if review["decision"] != "REVIEW_ONLY":
        return SimulatedOutcome(
            "BLOCKED", "NOT_ATTEMPTED", record_id, True, 0,
        )

    # Durable PREPARED event must exist before the mock attempt.
    append_simulation_event(path, record_id, "SIMULATION_PREPARED", timestamp=now)
    # Pure serialization exercise. No signing material or network transport.
    body = encode_boolean_switch_command(intent.desired_on)
    if not body.startswith(b'{"commands":[{"code":"switch","value":'):
        raise RuntimeError("Unexpected simulated command encoding")
    # Durable ATTEMPTED marker before mock execution. If interrupted after
    # this step, absence of RESULT means UNKNOWN, never assume success.
    append_simulation_event(path, record_id, "SIMULATION_ATTEMPTED", timestamp=now)

    # One simulated attempt, never retry. A successful mock acknowledgement
    # alone cannot prove state change. Readback is an independent mock step.
    outcomes = {
        "confirmed": "SIMULATED_CONFIRMED",
        "rejected": "SIMULATED_REJECTED",
        "timeout": "SIMULATED_UNKNOWN",
        "unchanged": "SIMULATED_STATE_MISMATCH",
        "read_error": "SIMULATED_UNKNOWN",
    }
    append_simulation_event(
        path, record_id, "SIMULATION_RESULT",
        timestamp=now, outcome=outcomes[scenario],
    )
    return SimulatedOutcome(
        "REVIEW_ONLY", outcomes[scenario], record_id, True, 1,
    )


__all__ = ("SimulatedOutcome", "simulate_power_workflow")
