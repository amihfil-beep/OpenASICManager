"""Fail-closed, OFFLINE-ONLY preflight for future Tuya power control.

No sockets, HTTP routes, Tuya device IDs, command queues or electrical calls.
A successful review is never authorization to dispatch commands.
"""
from dataclasses import dataclass
import re

from power_devices.cache import _farm_number

ADMIN_ACTOR = "WEB:asicadmin"
ACTOR_PATTERN = re.compile(r"WEB:[A-Za-z0-9._@-]{1,64}\Z")
REQUEST_KEY_PATTERN = re.compile(r"[a-f0-9]{32}\Z")
MAX_OBSERVATION_AGE_SECONDS = 30


@dataclass(frozen=True)
class PowerIntent:
    request_key: str
    actor: str
    label: str
    desired_on: bool
    observed_state: str
    observed_at: int
    confirmation: str


@dataclass(frozen=True)
class SafetyEvidence:
    # All flags MUST be independently established by the future privileged
    # worker. None may originate from an untrusted browser request.
    trusted_reverse_proxy: bool = False
    administrator_verified: bool = False
    physical_mapping_verified: bool = False
    onsite_recovery_ready: bool = False
    maintenance_window_active: bool = False
    device_online: bool = False
    unique_boolean_switch_function: bool = False
    no_active_asic_jobs: bool = False
    downstream_safe_to_switch: bool = False


def review_power_intent(intent, evidence, *, now):
    """Return sanitized review details, ALWAYS without a dispatch capability."""
    if not isinstance(intent, PowerIntent):
        raise ValueError("Invalid power intent")
    if not isinstance(evidence, SafetyEvidence):
        raise ValueError("Invalid safety evidence")
    if not isinstance(now, int) or type(now) is not int or now <= 0:
        raise ValueError("Invalid server timestamp")

    _farm_number(intent.label)
    if type(intent.desired_on) is not bool:
        raise ValueError("Power target must be Boolean")
    if not isinstance(intent.request_key, str) or not REQUEST_KEY_PATTERN.fullmatch(
        intent.request_key
    ):
        raise ValueError("Invalid intent identifier")
    if (not isinstance(intent.actor, str) or
            (intent.actor != "LOCAL" and not ACTOR_PATTERN.fullmatch(intent.actor))):
        raise ValueError("Invalid identity")
    if intent.observed_state not in ("ON", "OFF", "UNKNOWN"):
        raise ValueError("Invalid observation")
    if type(intent.observed_at) is not int or intent.observed_at <= 0:
        raise ValueError("Invalid observation time")
    if not isinstance(intent.confirmation, str) or len(intent.confirmation) > 100:
        raise ValueError("Invalid confirmation")

    # The order of reason codes is stable, suitable for audit-only logging.
    reasons = []
    if intent.actor != ADMIN_ACTOR or not (
        evidence.trusted_reverse_proxy and evidence.administrator_verified
    ):
        reasons.append("ADMIN_IDENTITY_NOT_VERIFIED")
    if not evidence.physical_mapping_verified:
        reasons.append("PHYSICAL_MAPPING_NOT_VERIFIED")
    if not evidence.onsite_recovery_ready:
        reasons.append("ONSITE_RECOVERY_NOT_READY")
    if not evidence.maintenance_window_active:
        reasons.append("OUTSIDE_MAINTENANCE_WINDOW")
    if not evidence.device_online:
        reasons.append("DEVICE_NOT_CONFIRMED_ONLINE")
    if not evidence.unique_boolean_switch_function:
        reasons.append("BOOLEAN_SWITCH_NOT_CONFIRMED")
    if not evidence.no_active_asic_jobs:
        reasons.append("ASIC_CONTROL_JOBS_NOT_CLEARED")
    if not evidence.downstream_safe_to_switch:
        reasons.append("DOWNSTREAM_LOAD_NOT_CLEARED")

    if (intent.observed_at > now + 2
            or now - intent.observed_at > MAX_OBSERVATION_AGE_SECONDS):
        reasons.append("LIVE_STATUS_NOT_FRESH")
    if intent.observed_state == "UNKNOWN":
        reasons.append("RELAY_STATE_UNKNOWN")
    elif intent.observed_state == ("ON" if intent.desired_on else "OFF"):
        reasons.append("TARGET_ALREADY_REPORTED")

    action_word = "ВКЛЮЧИТЬ" if intent.desired_on else "ОТКЛЮЧИТЬ"
    expected_confirmation = f"{action_word} ПИТАНИЕ {intent.label}"
    if intent.confirmation != expected_confirmation:
        reasons.append("EXPLICIT_CONFIRMATION_MISSING")

    for field in SafetyEvidence.__dataclass_fields__:
        if type(getattr(evidence, field)) is not bool:
            raise ValueError("Safety assertions must be Boolean")

    return {
        "device": intent.label,
        "action": "ON" if intent.desired_on else "OFF",
        "decision": "REVIEW_ONLY" if not reasons else "BLOCKED",
        "reason_codes": reasons,
        "evidence_complete": not reasons,
        # No method/flag/return value can authorize a live command.
        "electrical_command_sent": False,
        "control_enabled": False,
        "dispatchable": False,
    }


__all__ = (
    "PowerIntent", "SafetyEvidence", "review_power_intent",
)
