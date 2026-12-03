"""Dispatch ledger RC acceptance: distinct from denial/simulation audits."""
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from power_devices.dispatch_audit.repository import (
    DispatchAuditError, record_dispatch_phase, read_attempt_state,
)


class DispatchLedgerAcceptance(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name) / "power-control-dispatch.sqlite3")
        self.request_id = "a" * 32

    def write(self, phase="PREPARED", **kwargs):
        return record_dispatch_phase(
            request_id=self.request_id, label="1.1", action="OFF",
            phase=phase, occurred_at=1796210010,
            path=self.path, **kwargs,
        )

    def test_prepared_is_durable_but_not_a_send(self):
        result = self.write()
        self.assertEqual(result["phase"], "PREPARED")
        self.assertFalse(result["dispatchable"])
        self.assertFalse(result["electrical_command_sent"])
        self.assertEqual(read_attempt_state(
            request_id=self.request_id, path=self.path,
        ), "NOT_SENT")
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_replay_is_rejected(self):
        self.write()
        with self.assertRaisesRegex(DispatchAuditError, "Replay"):
            self.write()

    def test_send_attempt_and_result_permanently_disabled(self):
        self.write()
        for phase, extra in (
            ("SEND_STARTED", {}),
            ("RESULT_REPORTED", {"outcome": "REPORTED_TARGET"}),
        ):
            with self.subTest(phase=phase):
                with self.assertRaises(DispatchAuditError):
                    self.write(phase, **extra)
        self.assertEqual(read_attempt_state(
            request_id=self.request_id, path=self.path,
        ), "NOT_SENT")

    def test_outcome_cannot_be_forged_as_success(self):
        with self.assertRaises(DispatchAuditError):
            self.write("RESULT_REPORTED", outcome="SUCCESS")
        with self.assertRaises(DispatchAuditError):
            self.write("PREPARED", outcome="REPORTED_TARGET")

    def test_cannot_modify_audit_rows(self):
        self.write()
        with sqlite3.connect(self.path) as conn:
            for statement in (
                "DELETE FROM dispatch_attempt",
                "UPDATE dispatch_attempt SET dispatch_enabled=1",
                "DELETE FROM dispatch_event",
                "UPDATE dispatch_event SET phase='SEND_STARTED'",
            ):
                with self.subTest(statement=statement):
                    with self.assertRaises(sqlite3.IntegrityError):
                        conn.execute(statement)

    def test_untrusted_or_duplicate_circuit_is_rejected(self):
        with self.assertRaises(DispatchAuditError):
            record_dispatch_phase(
                request_id=self.request_id, label="1.1,1.2",
                action="OFF", phase="PREPARED", occurred_at=1796210010,
                path=self.path,
            )

    def test_missing_ledger_is_not_a_completed_dispatch(self):
        self.assertEqual(read_attempt_state(
            request_id=self.request_id, path=self.path,
        ), "NOT_FOUND")

    def test_private_directory_is_required(self):
        parent = Path(self.path).parent
        os.chmod(parent, 0o755)
        with self.assertRaises(DispatchAuditError):
            self.write()


if __name__ == "__main__":
    unittest.main()
