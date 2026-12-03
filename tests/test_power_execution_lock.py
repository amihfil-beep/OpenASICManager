"""Crash-safe power reservation is single-writer per circuit, NO sending."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import sqlite3
import tempfile
import unittest

from power_devices.execution_lock.repository import (
    CircuitLockError, reserve_circuit, record_execution_phase,
    inspect_circuit_lock,
)


class CircuitReservationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        private = Path(temp.name) / "private"
        private.mkdir(mode=0o700)
        self.path = str(private / "power-operation-locks.sqlite3")

    def reserve(self, request_id="a" * 32, label="1.1", action="OFF"):
        return reserve_circuit(
            request_id=request_id, label=label, action=action,
            now=1000, path=self.path,
        )

    def phase(self, request_id="a" * 32, phase="SEND_STARTED",
              now=1001, outcome=None):
        return record_execution_phase(
            request_id=request_id, phase=phase, now=now,
            outcome=outcome, path=self.path,
        )

    def test_reserved_circuit_blocks_other_requests(self):
        first = self.reserve()
        self.assertTrue(first["circuit_locked"])
        self.assertFalse(first["dispatchable"])
        self.assertFalse(first["electrical_command_sent"])
        with self.assertRaises(CircuitLockError):
            self.reserve("b" * 32, action="ON")
        with self.assertRaises(CircuitLockError):
            self.reserve()

    def test_send_start_is_persisted_before_any_separate_network_call(self):
        self.reserve()
        state = self.phase()
        self.assertEqual(state["state"], "SEND_STARTED")
        self.assertIsNone(state["electrical_command_sent"])
        self.assertEqual(
            inspect_circuit_lock(label="1.1", path=self.path)["state"],
            "SEND_STARTED",
        )
        with self.assertRaises(CircuitLockError):
            self.phase()

    def test_restart_after_send_start_keeps_circuit_locked(self):
        self.reserve()
        self.phase()
        # A new SQLite connection sees the same crash-recovery state.
        self.assertTrue(inspect_circuit_lock(
            label="1.1", path=self.path,
        )["locked"])
        with self.assertRaises(CircuitLockError):
            self.reserve("b" * 32)

    def test_result_still_requires_independent_reconciliation(self):
        self.reserve()
        self.phase()
        state = self.phase(
            phase="RESULT_REPORTED", now=1002, outcome="REPORTED_TARGET",
        )
        self.assertEqual(state["state"], "AWAITING_RECONCILIATION")
        self.assertTrue(state["circuit_locked"])
        with self.assertRaises(CircuitLockError):
            self.reserve("b" * 32, action="ON")
        with self.assertRaises(CircuitLockError):
            self.phase(
                phase="RESULT_REPORTED", now=1003, outcome="REPORTED_TARGET",
            )

    def test_error_or_unknown_result_never_clears_circuit(self):
        for result in ("UNKNOWN", "REJECTED", "REPORTED_MISMATCH"):
            with self.subTest(result=result):
                temp = tempfile.TemporaryDirectory()
                try:
                    path = str(Path(temp.name) / "power-operation-locks.sqlite3")
                    reserve_circuit(
                        request_id="a" * 32, label="1.1",
                        action="OFF", now=1000, path=path,
                    )
                    record_execution_phase(
                        request_id="a" * 32, phase="SEND_STARTED",
                        now=1001, path=path,
                    )
                    record_execution_phase(
                        request_id="a" * 32, phase="RESULT_REPORTED",
                        outcome=result, now=1002, path=path,
                    )
                    self.assertTrue(inspect_circuit_lock(
                        label="1.1", path=path,
                    )["locked"])
                finally:
                    temp.cleanup()

    def test_concurrent_reservations_one_wins(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [
                pool.submit(self.reserve, f"{x:032x}")
                for x in range(1, 9)
            ]
            wins = 0
            blocked = 0
            for f in futures:
                try:
                    self.assertTrue(f.result()["circuit_locked"])
                    wins += 1
                except CircuitLockError:
                    blocked += 1
        self.assertEqual((wins, blocked), (1, 7))

    def test_different_circuits_may_be_reserved_independently(self):
        self.reserve(label="1.1")
        second = self.reserve("b" * 32, label="1.2")
        self.assertEqual(second["state"], "RESERVED")
        self.assertTrue(inspect_circuit_lock(
            label="1.2", path=self.path,
        )["locked"])

    def test_bad_ordering_and_input_fail_closed(self):
        for change in (
            {"request_id": "bad"},
            {"label": "1.31"},
            {"action": "REBOOT"},
        ):
            with self.subTest(change=change):
                with self.assertRaises(CircuitLockError):
                    self.reserve(**change)
        with self.assertRaises(CircuitLockError):
            self.phase()
        self.reserve()
        with self.assertRaises(CircuitLockError):
            self.phase(phase="RESULT_REPORTED", outcome="REPORTED_TARGET")
        with self.assertRaises(CircuitLockError):
            self.phase(now=999)
        self.assertEqual(inspect_circuit_lock(
            label="1.1", path=self.path,
        )["state"], "RESERVED")

    def test_history_append_only_permissions(self):
        self.reserve()
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        with sqlite3.connect(self.path) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM circuit_attempt_event")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    "UPDATE circuit_attempt_event SET phase='SEND_STARTED'"
                )

    def test_no_live_sender_or_command_generator(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "app/power_devices/execution_lock/repository.py"
        ).read_text(encoding="utf-8")
        for prohibited in (
            "https_transport", "send_once(", "requests.post(",
            "urlopen(", "worker_unix_deny", "TuyaSingleCommandHTTPS",
        ):
            self.assertNotIn(prohibited, source)


if __name__ == "__main__":
    unittest.main()
