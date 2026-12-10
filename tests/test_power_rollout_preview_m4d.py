"""M4d preview tests: all operations simulated; never start systemd."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

from module_sdk.power_storage.version_selection.repository import VersionSelectionLedger
from module_sdk.power_rollout_preview import (
    build_power_rollout_preview, PowerRolloutPlanError,
)

A, B = "a" * 64, "b" * 64


def trusted(digest):
    return {"digest": digest, "module_id": "org.openasicmanager.power",
            "runtime_verified": True, "activation_authorized": False}


class PowerRolloutPreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "selections.sqlite3"
        self.ledger = VersionSelectionLedger(self.db)
        self.ledger.initialize()
        self.proposal = self.ledger.propose(
            slug="power", candidate_digest=B, current_digest=A,
            operator="asicadmin",
        )

    def build(self, **kw):
        return build_power_rollout_preview(
            operation_id=self.proposal["operation_id"],
            selection_db=self.db,
            exec_root=self.temp.name,
            module_gid=1000, owner_uid=0,
            operator="asicadmin",
            unit_runner=lambda *args, **kwargs: None,
            **kw
        )

    def test_preview_requires_both_versions_and_stopped_unit(self):
        with patch("module_sdk.power_rollout_preview.verify_power_runtime",
                   side_effect=[trusted(B), trusted(A)]) as verify, patch(
                   "module_sdk.power_rollout_preview.require_stopped_and_pinned",
                   return_value=SimpleNamespace(eligible=True, active=False)) as unit:
            plan = self.build()
        self.assertEqual(verify.call_count, 2)
        unit.assert_called_once()
        self.assertFalse(plan["ready_to_execute"])
        self.assertEqual(plan["service_action"], "NONE")
        self.assertFalse(plan["automatic_rollback"])
        self.assertFalse(plan["hardware_dispatch"])
        self.assertEqual(plan["steps"][-1]["action"],
                         "MANUAL_ROLLBACK_ONLY_IF_VERIFIED")

    def test_uncertain_proposal_fails_before_reading_service(self):
        self.ledger.mark_uncertain(
            slug="power", operation_id=self.proposal["operation_id"],
            operator="asicadmin",
        )
        with patch("module_sdk.power_rollout_preview.verify_power_runtime") as check:
            with self.assertRaises(PowerRolloutPlanError):
                self.build()
            check.assert_not_called()

    def test_changed_operation_id_fails(self):
        with patch("module_sdk.power_rollout_preview.verify_power_runtime") as check:
            with self.assertRaises(PowerRolloutPlanError):
                build_power_rollout_preview(
                    operation_id="11111111-1111-4111-8111-111111111111",
                    selection_db=self.db, exec_root=self.temp.name,
                    owner_uid=0, module_gid=1000,
                    operator="asicadmin", unit_runner=lambda *_args, **_kw: None,
                )
            check.assert_not_called()

    def test_modified_runtime_refused(self):
        with patch("module_sdk.power_rollout_preview.verify_power_runtime",
                   side_effect=ValueError("drift")), patch(
                   "module_sdk.power_rollout_preview.require_stopped_and_pinned"
                   ) as unit:
            with self.assertRaises(ValueError):
                self.build()
            unit.assert_not_called()

    def test_no_default_systemd_calls(self):
        with patch("module_sdk.power_rollout_preview.verify_power_runtime",
                   side_effect=[trusted(B), trusted(A)]):
            with self.assertRaises(PowerRolloutPlanError):
                build_power_rollout_preview(
                    operation_id=self.proposal["operation_id"],
                    selection_db=self.db, exec_root=self.temp.name,
                    owner_uid=0, module_gid=1000, operator="asicadmin",
                )

    def test_unauthorized_identity_fails(self):
        with patch("module_sdk.power_rollout_preview.verify_power_runtime") as check:
            with self.assertRaises(PowerRolloutPlanError):
                build_power_rollout_preview(
                    operation_id=self.proposal["operation_id"],
                    selection_db=self.db, exec_root=self.temp.name,
                    owner_uid=0, module_gid=1000, operator="engineer",
                )
            check.assert_not_called()


if __name__ == "__main__":
    unittest.main()
