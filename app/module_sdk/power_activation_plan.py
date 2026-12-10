"""M4d/2 Power version change proposal, not runtime activation.

A human review of this proposal is required before any systemd changes.
The function uses the M4d/1 full-file integrity preflight and durable ledger.
"""
from module_sdk.runtime_binding import verify_installed_version
from module_sdk.power_storage.version_selection.repository import (
    VersionSelectionLedger, VersionSelectionError,
)


class PowerActivationPlanError(ValueError):
    """Power activation proposal refused."""


def prepare_power_version(*, candidate_digest, root, selection_db,
                          current_digest=None, operator,
                          installed_owner_uid=0):
    """Return a reviewable, non-executing proposal tied to exact package hash."""
    if operator != "asicadmin":
        raise PowerActivationPlanError("Administrator approval required")
    # Verify both the candidate and the rollback target before reserving.
    candidate = verify_installed_version(
        slug="power", digest=candidate_digest, root=root,
        owner_uid=installed_owner_uid,
    )
    if current_digest is not None:
        previous = verify_installed_version(
            slug="power", digest=current_digest, root=root,
            owner_uid=installed_owner_uid,
        )
        if previous["module_id"] != candidate["module_id"]:
            raise PowerActivationPlanError("Rollback identity mismatch")
    ledger = VersionSelectionLedger(selection_db)
    ledger.initialize()
    result = ledger.propose(
        slug="power", candidate_digest=candidate_digest,
        current_digest=current_digest, operator=operator
    )
    return {
        "operation_id": result["operation_id"],
        "slug": "power",
        "module_id": candidate["module_id"],
        "candidate_sha256": candidate_digest,
        "rollback_sha256": current_digest,
        "state": "STAGED",
        "service_action": "NONE",
        "hardware_dispatch": False,
        "requires_manual_activation_review": True,
    }
