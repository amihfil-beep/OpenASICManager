"""Test-only whole-attempt rehearsal: NEVER a physical power executor.

The only accepted adapter is InjectedTuyaCommandTransport(test_mode=True).
This module cannot instantiate TuyaSingleCommandHTTPS, load cloud secrets,
issue approvals or authorize real dispatch. It rehearses the exact order:
preflight -> consumed approval -> PREPARED -> reserved -> SEND_STARTED ->
ONE synthetic POST -> synthetic readback -> result. Each attempt stays locked.
"""
from dataclasses import dataclass
import json

from power_devices.command_transport import (
    InjectedTuyaCommandTransport, PowerTransportError,
    interpret_switch_readback,
)
from power_devices.execution_lock.repository import (
    CircuitLockError, reserve_circuit, record_execution_phase,
)
from power_devices.offline_trial_integration import prepare_offline_trial


@dataclass(frozen=True)
class RehearsalResult:
    state: str
    synthetic_attempts: int
    circuit_locked: bool
    nonce_consumed: bool
    electrical_command_sent: bool = False
    dispatchable: bool = False


def rehearse_single_power_attempt(
    *, claims, signature_hex, verification_key, actor, device, action,
    request_id, now, observed_at, telemetry, cloud_online, miner_ip,
    miner_active_jobs, nonce_path, dispatch_path, lock_path,
    prepared, transport, synthetic_readback,
):
    """Run one mocked action with crash-safe journaling, no live sender.

    A readback callable must be synthetic and is NEVER a Tuya live query.
    The transport adapter is a strict fake; this is not physical authority.
    """
    if type(transport) is not InjectedTuyaCommandTransport:
        raise ValueError("Only injected test transport is permitted")
    if not callable(synthetic_readback):
        raise ValueError("Synthetic readback callable required")
    if device != "1.1" or action not in ("OFF", "ON"):
        raise ValueError("Only circuit 1.1 ON/OFF rehearsal is supported")
    if type(prepared) is not dict or set(prepared) != {
        "path", "body", "headers",
    }:
        raise ValueError("Malformed synthetic switch request")
    try:
        body = json.loads(prepared["body"])
        expected_on = action == "ON"
        if (type(body) is not dict or set(body) != {"commands"}
                or type(body["commands"]) is not list
                or len(body["commands"]) != 1
                or type(body["commands"][0]) is not dict
                or body["commands"][0] != {
                    "code": "switch", "value": expected_on,
                }):
            raise ValueError("Synthetic command does not match approved action")
    except (ValueError, KeyError, TypeError):
        raise ValueError("Synthetic command does not match approved action") from None

    review = prepare_offline_trial(
        claims=claims, signature_hex=signature_hex,
        verification_key=verification_key, actor=actor, device=device,
        action=action, request_id=request_id, now=now,
        observed_at=observed_at, telemetry=telemetry,
        cloud_online=cloud_online, miner_ip=miner_ip,
        miner_active_jobs=miner_active_jobs,
        nonce_path=nonce_path, dispatch_path=dispatch_path,
    )
    if review.reason_codes != ("PHYSICAL_DISPATCH_DISABLED",):
        return RehearsalResult(
            "BLOCKED", 0, False, review.nonce_consumed,
        )
    # This special reason authorizes SIMULATION ONLY, never a Tuya POST.
    try:
        reserve_circuit(
            request_id=request_id, label=device, action=action,
            now=now, path=lock_path,
        )
    except CircuitLockError:
        return RehearsalResult("CIRCUIT_LOCKED", 0, True, True)

    # Committed before even invoking the synthetic transport.
    try:
        record_execution_phase(
            request_id=request_id, phase="SEND_STARTED",
            now=now, path=lock_path,
        )
    except CircuitLockError:
        return RehearsalResult("UNKNOWN", 0, True, True)

    attempts = 1
    try:
        ack = transport.send_once(prepared)
        if ack == "REJECTED":
            outcome = "REJECTED"
        elif ack != "ACKNOWLEDGED_NOT_VERIFIED":
            outcome = "UNKNOWN"
        else:
            rows = synthetic_readback()
            result = interpret_switch_readback(rows, expected_on)
            outcome = result if result in (
                "REPORTED_TARGET", "REPORTED_MISMATCH",
            ) else "UNKNOWN"
    except Exception:
        # A timeout or a readback failure cannot prove absence of a command.
        outcome = "UNKNOWN"

    try:
        record_execution_phase(
            request_id=request_id, phase="RESULT_REPORTED",
            outcome=outcome, now=now + 1, path=lock_path,
        )
    except CircuitLockError:
        return RehearsalResult("UNKNOWN", attempts, True, True)
    return RehearsalResult(outcome, attempts, True, True)


__all__ = ("RehearsalResult", "rehearse_single_power_attempt")
