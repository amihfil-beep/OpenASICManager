"""Offline integration of approval, nonce, observation and audit: NO SEND.

This acceptance harness is intentionally NOT an executor. It can only
persist PREPARED evidence. It does not import Tuya HTTP, hold cloud secrets,
or issue physical commands. Production dispatch remains disabled in SQLite.
"""
from dataclasses import dataclass

from power_devices.dispatch_audit.repository import (
    DispatchAuditError, record_dispatch_phase,
)
from power_devices.sy1_observation_gate import review_sy1_observation
from power_devices.worker_approval_nonce import (
    NonceLedgerError, verify_and_consume_approval,
)


@dataclass(frozen=True)
class DryRunDecision:
    decision: str
    reason_codes: tuple[str, ...]
    intent_recorded: bool
    nonce_consumed: bool
    dispatchable: bool = False
    electrical_command_sent: bool = False


def prepare_offline_trial(
    *, claims, signature_hex, verification_key, actor, device, action,
    request_id, now, observed_at, telemetry, cloud_online, miner_ip,
    miner_active_jobs, nonce_path, dispatch_path,
):
    """Review fresh evidence, consume a scoped proof, record PREPARED only.

    On invalid input or any persistence failure: return BLOCKED and never
    call any network transport. A consumed nonce cannot be reused even if
    downstream journal persistence fails; issue a new approval in a real
    independently verified workflow.
    """
    observation = review_sy1_observation(
        telemetry=telemetry, requested_action=action,
        observed_at=observed_at, now=now,
        cloud_online=cloud_online, miner_ip=miner_ip,
        miner_active_jobs=miner_active_jobs,
    )
    if any(code != "INDEPENDENT_DISPATCH_AUTHORIZATION_NOT_IMPLEMENTED"
           for code in observation.reason_codes):
        return DryRunDecision(
            "BLOCKED", observation.reason_codes, False, False,
        )
    if device != "1.1":
        return DryRunDecision(
            "BLOCKED", ("CIRCUIT_NOT_ACCEPTED_FOR_TRIAL",), False, False,
        )
    try:
        verify_and_consume_approval(
            claims=claims, signature_hex=signature_hex,
            verification_key=verification_key,
            actor=actor, device=device, action=action, now=now,
            path=nonce_path,
        )
    except NonceLedgerError:
        return DryRunDecision(
            "BLOCKED", ("APPROVAL_PROOF_OR_REPLAY_REJECTED",),
            False, False,
        )
    try:
        evidence = record_dispatch_phase(
            request_id=request_id, label=device, action=action,
            phase="PREPARED", occurred_at=now, path=dispatch_path,
        )
        if evidence["dispatchable"] is not False:
            raise DispatchAuditError("Unexpected dispatch authorization")
    except DispatchAuditError:
        return DryRunDecision(
            "BLOCKED", ("DISPATCH_INTENT_AUDIT_FAILED",),
            False, True,
        )
    return DryRunDecision(
        "BLOCKED", ("PHYSICAL_DISPATCH_DISABLED",),
        True, True,
    )


__all__ = ("DryRunDecision", "prepare_offline_trial")
