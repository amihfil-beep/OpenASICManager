"""M4d/2 durable proposals: no systemctl, no hardware and no active flip."""
import tempfile
import threading
import unittest
from pathlib import Path

from module_sdk.power_storage.version_selection.repository import (
    VersionSelectionLedger, VersionSelectionError,
)


A = "a" * 64
B = "b" * 64
C = "c" * 64


class VersionSelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "selections.sqlite3"
        self.ledger = VersionSelectionLedger(self.path)
        self.ledger.initialize()

    def propose(self, **kw):
        return self.ledger.propose(
            slug="power", candidate_digest=B, current_digest=A,
            operator="asicadmin", **kw
        )

    def test_proposal_never_activates(self):
        result = self.propose()
        self.assertFalse(result["activated"])
        self.assertEqual(self.ledger.get("power")["current_digest"], A)
        self.assertEqual(self.ledger.get("power")["candidate_digest"], B)

    def test_proposal_persists_after_reopen(self):
        self.propose()
        other = VersionSelectionLedger(self.path)
        self.assertEqual(other.get("power")["state"], "STAGED")
        self.assertEqual(other.get("power")["previous_digest"], A)

    def test_single_flight_and_no_auto_retry(self):
        result = self.propose()
        with self.assertRaises(VersionSelectionError):
            self.propose()
        self.ledger.mark_uncertain(
            slug="power", operation_id=result["operation_id"], operator="asicadmin"
        )
        with self.assertRaises(VersionSelectionError):
            self.propose()
        with self.assertRaises(VersionSelectionError):
            self.ledger.discard_unactivated(
                slug="power", operation_id=result["operation_id"], operator="asicadmin"
            )
        self.assertEqual(self.ledger.get("power")["state"], "RECOVERY_REQUIRED")

    def test_admin_only(self):
        with self.assertRaises(VersionSelectionError):
            self.ledger.propose(slug="power", candidate_digest=B,
                                current_digest=A, operator="engineer")
        self.assertIsNone(self.ledger.get("power"))

    def test_invalid_digest(self):
        with self.assertRaises(VersionSelectionError):
            self.ledger.propose(slug="power", candidate_digest="../../evil",
                                current_digest=A, operator="asicadmin")

    def test_cannot_select_current(self):
        with self.assertRaises(VersionSelectionError):
            self.ledger.propose(slug="power", candidate_digest=A,
                                current_digest=A, operator="asicadmin")

    def test_discard_only_unactivated(self):
        result = self.propose()
        self.ledger.discard_unactivated(
            slug="power", operation_id=result["operation_id"], operator="asicadmin"
        )
        self.assertIsNone(self.ledger.get("power"))
        again = self.propose()
        self.assertNotEqual(result["operation_id"], again["operation_id"])

    def test_mismatched_operation_does_not_clear(self):
        result = self.propose()
        with self.assertRaises(VersionSelectionError):
            self.ledger.discard_unactivated(
                slug="power", operation_id="different", operator="asicadmin"
            )
        self.assertEqual(self.ledger.get("power")["operation_id"],
                         result["operation_id"])

    def test_concurrent_proposals_allow_only_one(self):
        start = threading.Barrier(2)
        results = []
        errors = []

        def run():
            try:
                start.wait(timeout=5)
                results.append(VersionSelectionLedger(self.path).propose(
                    slug="power", candidate_digest=B, current_digest=A,
                    operator="asicadmin"
                ))
            except VersionSelectionError as exc:
                errors.append(str(exc))

        jobs = [threading.Thread(target=run) for _ in range(2)]
        for job in jobs:
            job.start()
        for job in jobs:
            job.join(timeout=10)
        self.assertEqual(len(results), 1)
        self.assertEqual(len(errors), 1)
        self.assertEqual(self.ledger.get("power")["state"], "STAGED")


if __name__ == "__main__":
    unittest.main()
