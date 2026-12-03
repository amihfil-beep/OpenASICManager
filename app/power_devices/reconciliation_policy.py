"""Conservative reconciliation review after a possible Tuya switch attempt.

PURE DATA POLICY: no network requests, no journal mutation, no authorization,
and never any electrical dispatch. A Tuya status GET is a reported state only,
not physical contact verification. An ON operation additionally needs an
independent operational check for ASIC-081 before manual reconciliation.
"""
from dataclasses import dataclass

from power_devices.sy1_telemetry import SY1Telemetry


@dataclass(frozen=True)
class ReconciliationReview:
    decision: str
    reason_codes: tuple[str, ...]
    can_record_manual_reconciliation: bool = False
    dispatchable: bool = False
    electrical_command_sent: bool = False


def review_manual_reconciliation(
    *, circuit, miner_id, miner_ip, action, journal_state, journal_outcome,
    telemetry, cloud_online, observed_at, now,
    onsite_observer_confirmed, operator_confirmed,
    miner_reachable, miner_control_jobs,
):
    """Review precise evidence; never unlock a circuit or retry a command.

    The human confirmations MUST originate from independent trusted channels
    in a later implementation, not JSON claims from a browser or web worker.
    An UNKNOWN outcome can be reviewed if independent physical observation
    and a fresh Tuya GET both agree; disagreement remains locked.
    """
    failures = []
    if circuit != "1.1" or type(circuit) is not str:
        failures.append("CIRCUIT_NOT_ACCEPTED")
    if type(miner_id) is not int or miner_id != 5:
        failures.append("MINER_ID_MISMATCH")
    if type(miner_ip) is not str or miner_ip != "192.168.1.81":
        failures.append("MINER_IP_MISMATCH")
    if type(action) is not str or action not in ("OFF", "ON"):
        failures.append("INVALID_POWER_ACTION")
    if journal_state != "AWAITING_RECONCILIATION":
        failures.append("JOURNAL_NOT_READY")
    if journal_outcome not in (
        "UNKNOWN", "REJECTED", "REPORTED_TARGET", "REPORTED_MISMATCH",
    ):
        failures.append("JOURNAL_OUTCOME_INVALID")
    if (
        type(now) is not int or type(observed_at) is not int
        or now <= 0 or observed_at <= 0
        or not 0 <= now - observed_at <= 10
    ):
        failures.append("OBSERVATION_STALE")
    if cloud_online is not True:
        failures.append("DEVICE_NOT_CONFIRMED_ONLINE")
    if type(telemetry) is not SY1Telemetry:
        failures.append("DEVICE_TELEMETRY_INVALID")
    else:
        if telemetry.online_reported is False:
            failures.append("DEVICE_REPORTS_OFFLINE")
        if telemetry.fault_bitmap is None:
            failures.append("FAULT_STATUS_MISSING")
        elif telemetry.fault_bitmap != 0:
            failures.append("ELECTRICAL_FAULT_REPORTED")
        if action in ("OFF", "ON") and telemetry.relay_reported != action:
            failures.append("RELAY_REPORTED_STATE_MISMATCH")
    if onsite_observer_confirmed is not True:
        failures.append("INDEPENDENT_ONSITE_OBSERVATION_REQUIRED")
    if operator_confirmed is not True:
        failures.append("SEPARATE_OPERATOR_CONFIRMATION_REQUIRED")
    if type(miner_control_jobs) is not int or miner_control_jobs < 0:
        failures.append("MINER_JOB_CHECK_UNAVAILABLE")
    elif miner_control_jobs != 0:
        failures.append("MINER_HAS_ACTIVE_CONTROL_JOBS")
    if action == "ON" and miner_reachable is not True:
        failures.append("MINER_NOT_VERIFIED_REACHABLE_AFTER_ON")
    if failures:
        return ReconciliationReview("KEEP_LOCKED", tuple(failures))
    return ReconciliationReview(
        "MANUAL_REVIEW_READY", (),
        can_record_manual_reconciliation=True,
    )


__all__ = ("ReconciliationReview", "review_manual_reconciliation")
