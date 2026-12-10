"""M4d/2 integration between integrity preflight and durable proposals."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from module_sdk.power_activation_plan import (
    prepare_power_version, PowerActivationPlanError,
)
from module_sdk.power_storage.version_selection.repository import VersionSelectionLedger


A, B = "a" * 64, "b" * 64


def evidence(digest):
    return {"slug": "power", "module_id": "org.openasicmanager.power",
            "package_sha256": digest, "verified_files": 2,
            "ready_to_execute": False}


class PowerPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "selections.sqlite3"

    def prepare(self, **kw):
        return prepare_power_version(
            candidate_digest=B, current_digest=A, root=self.temp.name,
            selection_db=self.db, operator="asicadmin", **kw
        )

    def test_exact_both_versions_verified_without_start(self):
        with patch("module_sdk.power_activation_plan.verify_installed_version",
                   side_effect=[evidence(B), evidence(A)]) as check:
            result = self.prepare()
        self.assertEqual(check.call_count, 2)
        self.assertEqual(result["service_action"], "NONE")
        self.assertFalse(result["hardware_dispatch"])
        self.assertTrue(result["requires_manual_activation_review"])
        self.assertEqual(VersionSelectionLedger(self.db).get("power")["state"], "STAGED")

    def test_failure_does_not_create_proposal(self):
        with patch("module_sdk.power_activation_plan.verify_installed_version",
                   side_effect=ValueError("corrupt")):
            with self.assertRaises(ValueError):
                self.prepare()
        self.assertFalse(self.db.exists())

    def test_rollback_identity_must_match(self):
        prior = dict(evidence(A), module_id="org.other.module")
        with patch("module_sdk.power_activation_plan.verify_installed_version",
                   side_effect=[evidence(B), prior]):
            with self.assertRaises(PowerActivationPlanError):
                self.prepare()
        self.assertFalse(self.db.exists())

    def test_refuse_non_admin_before_filesystem_reads(self):
        with patch("module_sdk.power_activation_plan.verify_installed_version") as check:
            with self.assertRaises(PowerActivationPlanError):
                prepare_power_version(
                    candidate_digest=B, current_digest=A, root=self.temp.name,
                    selection_db=self.db, operator="engineer"
                )
        check.assert_not_called()


if __name__ == "__main__":
    unittest.main()
