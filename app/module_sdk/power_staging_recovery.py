"""M4d/7 reviewed recovery of an uncertain staging Power service.

A recovery action can ONLY stop the preprovisioned, pinned test Power unit.
It cannot start a service, change its executable, clear the original journal,
change Core/Telegram, enable dispatch, or automatically roll back.
"""
from module_sdk.power_unit_contract import UNIT, inspect_power_unit
from module_sdk.power_storage.staging_activation.repository import (
    StagingActivationLedger,
)
from module_sdk.power_storage.staging_recovery.repository import (
    StagingRecoveryLedger,
)


class StagingRecoveryError(ValueError):
    """Manual recovery not authorized or service identity untrusted."""


def inspect_staging_recovery(*, operation_id, activation_db, runner,
                             operator):
    """Read-only reconciliation evidence, no service mutations."""
    if operator != "asicadmin" or runner is None or not callable(runner):
        raise StagingRecoveryError("Administrator and explicit runner required")
    record = StagingActivationLedger(activation_db).get(operation_id)
    if record is None or record["slug"] != "power":
        raise StagingRecoveryError("Unknown Power activation record")
    snapshot = inspect_power_unit(digest=record["candidate_digest"],
                                  runner=runner)
    if not snapshot.eligible:
        raise StagingRecoveryError("Power unit identity or sandbox has changed")
    if not snapshot.active and snapshot.main_pid != 0:
        raise StagingRecoveryError("Power status inconsistent")
    return {
        "operation_id": operation_id,
        "activation_state": record["state"],
        "candidate_sha256": record["candidate_digest"],
        "rollback_sha256": record["previous_digest"],
        "service_active": snapshot.active,
        "observed_pid": snapshot.main_pid,
        "action": "INSPECT_ONLY",
        "automatic_rollback": False,
        "hardware_dispatch": False,
    }


def stop_staging_power_for_recovery(*, operation_id, activation_db,
                                    recovery_db, operator, runner,
                                    staging_attested, dispatch_fenced):
    """One explicit, durably fenced stop of staging Power (not rollback).

    The original activation journal is retained, even after STOP_VERIFIED.
    A STOP_PENDING after process crash must be inspected manually; no replay.
    """
    if (operator != "asicadmin" or staging_attested is not True
            or dispatch_fenced is not True):
        raise StagingRecoveryError("Manual staging recovery not authorized")
    observation = inspect_staging_recovery(
        operation_id=operation_id, activation_db=activation_db,
        runner=runner, operator=operator
    )
    journal = StagingRecoveryLedger(recovery_db)
    journal.initialize()
    journal.begin(
        operation_id=operation_id,
        activation_state=observation["activation_state"],
        candidate_digest=observation["candidate_sha256"],
        operator=operator,
        observed_pid=observation["observed_pid"],
    )
    confirmed = False
    try:
        # No stop if the unit was already definitively inactive. Either way
        # we verify the same pinned systemd identity again afterwards.
        if observation["service_active"]:
            outcome = runner(
                ["systemctl", "stop", UNIT],
                capture_output=True, text=True, timeout=15, check=False,
            )
            if outcome.returncode != 0:
                raise StagingRecoveryError("Staging Power stop failed")
        post = inspect_power_unit(digest=observation["candidate_sha256"],
                                  runner=runner)
        confirmed = bool(post.eligible and not post.active and post.main_pid == 0)
    except Exception:
        confirmed = False
    result = journal.finish(operation_id=operation_id, stopped=confirmed)
    return {
        "operation_id": operation_id,
        "state": result,
        "stopped_verified": confirmed,
        "previous_version_started": False,
        "original_activation_record_preserved": True,
        "automatic_retry": False,
        "automatic_rollback": False,
        "hardware_dispatch": False,
    }
