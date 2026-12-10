"""M4d/6: explicitly opted-in systemd start for a reviewed staging host.

No default subprocess runner, network actuation, unit installation, enable,
automatic stop or rollback. The caller must supply independently verified
service fencing, immutable package approval and actual readiness probe.

This API MUST NOT be wired to the production Core, web UI or Tuya worker.
"""
from module_sdk.power_runtime_integrity import verify_power_runtime
from module_sdk.power_unit_contract import (
    UNIT, inspect_power_unit, require_stopped_and_pinned,
)
from module_sdk.power_storage.version_selection.repository import (
    VersionSelectionLedger,
)
from module_sdk.power_storage.staging_activation.repository import (
    StagingActivationLedger,
)


class StagingPowerActivationError(ValueError):
    """Staging activation not authorized or outcome cannot be trusted."""


def activate_staging_power(*, operation_id, selection_db, activation_db,
                           exec_root, module_gid, approved_digest,
                           staging_attested, dispatch_fenced, runner,
                           readiness, operator, owner_uid=0):
    """One explicit, durable attempt to start a preprovisioned staging unit.

    Runner must be a deliberately supplied systemctl transport. No
    subprocess default is provided. Status ambiguity fences further attempts.
    The authoritative production active-version state is never modified.
    """
    if (operator != "asicadmin" or staging_attested is not True
            or dispatch_fenced is not True or runner is None
            or readiness is None or not callable(runner)
            or not callable(readiness)):
        raise StagingPowerActivationError(
            "Staging authority or safe dispatch fencing not established"
        )
    selection = VersionSelectionLedger(selection_db).get("power")
    if (selection is None or selection["state"] != "STAGED"
            or selection["operation_id"] != operation_id
            or selection["operator"] != operator
            or selection["candidate_digest"] != approved_digest):
        raise StagingPowerActivationError("No matching approved staging proposal")
    candidate = verify_power_runtime(
        digest=approved_digest, exec_root=exec_root,
        owner_uid=owner_uid, module_gid=module_gid,
    )
    if selection["previous_digest"] is not None:
        previous = verify_power_runtime(
            digest=selection["previous_digest"], exec_root=exec_root,
            owner_uid=owner_uid, module_gid=module_gid,
        )
        if previous["module_id"] != candidate["module_id"]:
            raise StagingPowerActivationError("Rollback identity mismatch")
    require_stopped_and_pinned(digest=approved_digest, runner=runner)
    ledger = StagingActivationLedger(activation_db)
    ledger.initialize()
    # Persist STARTING and refuse ALL subsequent attempts before any service
    # mutation. A kill/crash after this point leaves STARTING, not retryable.
    ledger.begin(operation_id=operation_id,
                 candidate_digest=approved_digest,
                 previous_digest=selection["previous_digest"])
    try:
        # No shell, no interpolation, no dynamic unit/command selection.
        completed = runner(
            ["systemctl", "start", UNIT],
            capture_output=True, text=True, timeout=15, check=False,
        )
        if completed.returncode != 0:
            raise StagingPowerActivationError("Staging service start failed")
        unit = inspect_power_unit(digest=approved_digest, runner=runner)
        if not unit.eligible or not unit.active or unit.main_pid < 1:
            raise StagingPowerActivationError("Staging systemd status uncertain")
        # A caller-supplied probe MUST authenticate the local daemon and
        # validate the expected package/version. A bare is-active is NOT health.
        if readiness(approved_digest, unit.main_pid) is not True:
            raise StagingPowerActivationError("Staging readiness not verified")
    except Exception:
        # Deliberately do NOT stop, restart, or auto-rollback on uncertainty:
        # the service might be running. Physical dispatch remains fenced.
        ledger.finish(operation_id=operation_id, healthy=False)
        return {
            "operation_id": operation_id, "state": "RECOVERY_REQUIRED",
            "systemd_start_attempted": True, "health_verified": False,
            "production_version_changed": False, "hardware_dispatch": False,
            "automatic_retry": False, "automatic_rollback": False,
        }
    ledger.finish(operation_id=operation_id, healthy=True,
                  main_pid=unit.main_pid)
    return {
        "operation_id": operation_id, "state": "READY",
        "main_pid": unit.main_pid, "systemd_start_attempted": True,
        "health_verified": True, "production_version_changed": False,
        "hardware_dispatch": False, "automatic_retry": False,
        "automatic_rollback": False,
    }
