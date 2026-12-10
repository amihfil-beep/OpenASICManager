"""M4d/4: operator-reviewed Power rollout plan; NO side effects.

This is the last dry-run gate before designing the privileged executor.
The plan refuses stale proposals, unverifiable exported code, or a
currently active/changed systemd unit. Never starts or stops services.
"""
import uuid

from module_sdk.power_runtime_integrity import verify_power_runtime
from module_sdk.power_unit_contract import require_stopped_and_pinned
from module_sdk.power_storage.version_selection.repository import (
    VersionSelectionLedger,
)


class PowerRolloutPlanError(ValueError):
    """Staging rollout preflight denied."""


def build_power_rollout_preview(*, operation_id, selection_db, exec_root,
                               module_gid, operator, owner_uid=0,
                               unit_runner=None):
    """Produce a human-reviewable operation sequence, never execute steps."""
    if operator != "asicadmin":
        raise PowerRolloutPlanError("Administrator approval required")
    try:
        if str(uuid.UUID(operation_id)) != operation_id:
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise PowerRolloutPlanError("Invalid version operation ID") from None
    record = VersionSelectionLedger(selection_db).get("power")
    if (record is None or record["operation_id"] != operation_id
            or record["operator"] != operator or record["state"] != "STAGED"):
        raise PowerRolloutPlanError("No matching staged version proposal")
    candidate = record["candidate_digest"]
    previous = record["previous_digest"]
    validated = verify_power_runtime(
        digest=candidate, exec_root=exec_root,
        owner_uid=owner_uid, module_gid=module_gid,
    )
    if previous is not None:
        rollback = verify_power_runtime(
            digest=previous, exec_root=exec_root,
            owner_uid=owner_uid, module_gid=module_gid,
        )
        if validated["module_id"] != rollback["module_id"]:
            raise PowerRolloutPlanError("Rollback release module identity differs")
    if unit_runner is None:
        # Never instantiate a real systemctl runner implicitly here.
        raise PowerRolloutPlanError("Explicit read-only unit inspector required")
    require_stopped_and_pinned(digest=candidate, runner=unit_runner)
    steps = [
        {"sequence": 1, "action": "VERIFY_PINNED_UNIT", "digest": candidate},
        {"sequence": 2, "action": "REQUIRE_OPERATOR_EXECUTION_APPROVAL"},
        {"sequence": 3, "action": "FENCE_CORE_POWER_DISPATCH"},
        {"sequence": 4, "action": "VERIFY_RUNTIME_AGAIN_AT_EXECUTION"},
        {"sequence": 5, "action": "START_SERVICE_ONCE"},
        {"sequence": 6, "action": "VERIFY_HEALTH_AND_MAIN_PID"},
        {"sequence": 7, "action": "RECONCILE_DURABLE_LIFECYCLE"},
    ]
    if previous is not None:
        steps.append({
            "sequence": 8, "action": "MANUAL_ROLLBACK_ONLY_IF_VERIFIED",
            "digest": previous,
        })
    return {
        "operation_id": operation_id,
        "candidate_sha256": candidate,
        "rollback_sha256": previous,
        "module_id": validated["module_id"],
        "steps": steps,
        "ready_to_execute": False,
        "service_action": "NONE",
        "automatic_rollback": False,
        "hardware_dispatch": False,
    }
