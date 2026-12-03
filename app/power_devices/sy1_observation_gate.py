"""Pure pre-dispatch observation gate for SY1, still DENY-ONLY.

A recent HTTPS GET response can include Tuya-cached datapoints and does not
prove physical contact state or independently authorize an electrical action.
This module is a diagnostic gate, not a permission grant or a sender.
"""
from dataclasses import dataclass

from power_devices.sy1_telemetry import SY1Telemetry


@dataclass(frozen=True)
class ObservationReview:
    decision: str
    reason_codes: tuple[str, ...]
    dispatchable: bool = False
    electrical_command_sent: bool = False


def review_sy1_observation(
    *, telemetry, requested_action, observed_at, now, cloud_online,
    miner_ip, miner_active_jobs,
):
    """Compare exact state and bounded observation time; NEVER authorize send."""
    failures = []
    if (type(requested_action) is not str
            or requested_action not in ("ON", "OFF")):
        failures.append("INVALID_POWER_ACTION")
    if type(miner_ip) is not str or miner_ip != "192.168.1.81":
        failures.append("MINER_MAPPING_NOT_VERIFIED")
    if type(miner_active_jobs) is not int or miner_active_jobs < 0:
        failures.append("ASIC_JOB_CHECK_UNAVAILABLE")
    elif miner_active_jobs:
        failures.append("ASIC_HAS_ACTIVE_CONTROL_JOBS")
    if (type(now) is not int or type(observed_at) is not int
            or now <= 0 or observed_at <= 0
            or not 0 <= now - observed_at <= 10):
        failures.append("CLOUD_STATUS_OBSERVATION_STALE")
    if cloud_online is not True:
        failures.append("DEVICE_NOT_CONFIRMED_ONLINE")
    if type(telemetry) is not SY1Telemetry:
        failures.append("INVALID_DEVICE_TELEMETRY")
    else:
        if telemetry.online_reported is False:
            failures.append("DEVICE_REPORTS_OFFLINE")
        if telemetry.fault_bitmap is None:
            failures.append("DEVICE_FAULT_STATUS_MISSING")
        elif telemetry.fault_bitmap:
            failures.append("DEVICE_REPORTS_ELECTRICAL_FAULT")
        if requested_action == "OFF" and telemetry.relay_reported != "ON":
            failures.append("RELAY_PRESTATE_MISMATCH")
        if requested_action == "ON" and telemetry.relay_reported != "OFF":
            failures.append("RELAY_PRESTATE_MISMATCH")
    if not failures:
        # Even every green observation is NOT authority to switch power.
        failures.append("INDEPENDENT_DISPATCH_AUTHORIZATION_NOT_IMPLEMENTED")
    return ObservationReview("BLOCKED", tuple(failures))


__all__ = ("ObservationReview", "review_sy1_observation")
