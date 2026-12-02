"""Read-only audit integrity acceptance tests; no electrical operations."""
from dataclasses import replace
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from power_devices.control_audit import PowerAuditError, record_control_review
from power_devices.control_safety import PowerIntent, SafetyEvidence
from power_devices.audit_store.integrity import verify_control_audit


class PowerAuditIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        os.chmod(self.root, 0o700)
        self.path = self.root / "power-control-audit.sqlite3"
        self.intent = PowerIntent(
            request_key="d" * 32,
            actor="LOCAL",
            label="1.1",
            desired_on=False,
            observed_state="ON",
            observed_at=1796210000,
            confirmation="",
        )

    def tearDown(self):
        self.temp.cleanup()

    def create_audit(self):
        return record_control_review(
            self.path, self.intent, SafetyEvidence(), now=1796210010,
        )

    def test_missing_database_does_not_get_created(self):
        with self.assertRaises(PowerAuditError):
            verify_control_audit(self.path)
        self.assertFalse(self.path.exists())

    def test_valid_blocked_record_passes_without_modification(self):
        self.create_audit()
        before = self.path.read_bytes()
        summary = verify_control_audit(self.path)
        self.assertEqual(summary, {
            "integrity": "PASSED",
            "record_count": 1,
            "dispatch_attempted": False,
            "read_only": True,
        })
        self.assertEqual(before, self.path.read_bytes())

    def test_dropped_immutability_trigger_blocks_verification(self):
        self.create_audit()
        with sqlite3.connect(self.path) as conn:
            conn.execute("DROP TRIGGER power_control_review_immutable_delete")
        with self.assertRaisesRegex(PowerAuditError, "trigger missing"):
            verify_control_audit(self.path)

    def test_corrupt_database_denied(self):
        self.path.write_bytes(b"NOT SQLITE")
        self.path.chmod(0o600)
        with self.assertRaises(PowerAuditError):
            verify_control_audit(self.path)

    def test_symlink_and_insecure_mode_denied(self):
        self.create_audit()
        self.path.chmod(0o644)
        with self.assertRaisesRegex(PowerAuditError, "permissions"):
            verify_control_audit(self.path)
        self.path.chmod(0o600)
        link = self.root / "power-control-audit.sqlite3"
        target = self.root / "preserved"
        self.path.rename(target)
        link.symlink_to(target)
        with self.assertRaises(PowerAuditError):
            verify_control_audit(link)

    def test_invalid_reason_code_denied(self):
        self.create_audit()
        with sqlite3.connect(self.path) as conn:
            conn.execute("DROP TRIGGER power_control_review_immutable_update")
            conn.execute(
                "UPDATE power_control_review SET reason_codes = ?",
                ('["UNTRUSTED\\nCODE"]',),
            )
            conn.execute("""
                CREATE TRIGGER power_control_review_immutable_update
                BEFORE UPDATE ON power_control_review BEGIN
                    SELECT RAISE(ABORT, 'Power audit entries are immutable');
                END
            """)
        with self.assertRaisesRegex(PowerAuditError, "reason codes"):
            verify_control_audit(self.path)


if __name__ == "__main__":
    unittest.main()
