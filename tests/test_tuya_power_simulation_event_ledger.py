"""Immutable simulation lifecycle acceptance; never sends electricity commands."""
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from power_devices.audit_store.simulation_events import append_simulation_event
from power_devices.control_audit import PowerAuditError, record_control_review
from power_devices.control_safety import PowerIntent, SafetyEvidence
from power_devices.offline_executor_simulator import simulate_power_workflow


NOW = 1796210010


def proposal(key="e" * 32):
    return PowerIntent(
        request_key=key,
        actor="WEB:asicadmin",
        label="1.1",
        desired_on=False,
        observed_state="ON",
        observed_at=NOW - 5,
        confirmation="ОТКЛЮЧИТЬ ПИТАНИЕ 1.1",
    )


def evidence(physical=True):
    return SafetyEvidence(
        trusted_reverse_proxy=True,
        administrator_verified=True,
        physical_mapping_verified=physical,
        onsite_recovery_ready=True,
        maintenance_window_active=True,
        device_online=True,
        unique_boolean_switch_function=True,
        no_active_asic_jobs=True,
        downstream_safe_to_switch=True,
    )


class SimulationLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        os.chmod(self.root, 0o700)
        self.path = self.root / "power-control-audit.sqlite3"

    def tearDown(self):
        self.temp.cleanup()

    def review(self, key="e" * 32, physical=True):
        return record_control_review(
            self.path, proposal(key), evidence(physical), now=NOW,
        )["audit_record_id"]

    def events(self):
        with sqlite3.connect(self.path) as conn:
            return conn.execute(
                "SELECT phase, outcome FROM power_control_simulation_event ORDER BY id"
            ).fetchall()

    def test_complete_simulation_is_logged_in_order(self):
        result = simulate_power_workflow(
            self.path, proposal(), evidence(), now=NOW, scenario="confirmed",
        )
        self.assertEqual(result.outcome, "SIMULATED_CONFIRMED")
        self.assertEqual(self.events(), [
            ("SIMULATION_PREPARED", None),
            ("SIMULATION_ATTEMPTED", None),
            ("SIMULATION_RESULT", "SIMULATED_CONFIRMED"),
        ])
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(
                conn.execute("SELECT dispatch_attempted FROM power_control_review").fetchone(),
                (0,),
            )

    def test_blocked_review_never_creates_simulation_events(self):
        result = simulate_power_workflow(
            self.path, proposal(), evidence(False), now=NOW, scenario="confirmed",
        )
        self.assertEqual(result.simulated_command_attempts, 0)
        with sqlite3.connect(self.path) as conn:
            tables = conn.execute(
                "SELECT name FROM sqlite_master WHERE name='power_control_simulation_event'"
            ).fetchall()
        self.assertEqual(tables, [])

    def test_attempt_without_result_is_not_success(self):
        review = self.review()
        append_simulation_event(
            self.path, review, "SIMULATION_PREPARED", timestamp=NOW,
        )
        append_simulation_event(
            self.path, review, "SIMULATION_ATTEMPTED", timestamp=NOW,
        )
        self.assertEqual(self.events(), [
            ("SIMULATION_PREPARED", None),
            ("SIMULATION_ATTEMPTED", None),
        ])
        with self.assertRaises(PowerAuditError):
            append_simulation_event(
                self.path, review, "SIMULATION_ATTEMPTED", timestamp=NOW,
            )

    def test_replay_and_skipped_phase_denied(self):
        review = self.review()
        with self.assertRaises(PowerAuditError):
            append_simulation_event(
                self.path, review, "SIMULATION_RESULT",
                timestamp=NOW, outcome="SIMULATED_CONFIRMED",
            )
        append_simulation_event(
            self.path, review, "SIMULATION_PREPARED", timestamp=NOW,
        )
        with self.assertRaises(PowerAuditError):
            append_simulation_event(
                self.path, review, "SIMULATION_PREPARED", timestamp=NOW,
            )
        self.assertEqual(self.events(), [("SIMULATION_PREPARED", None)])

    def test_immutable_events(self):
        review = self.review()
        append_simulation_event(
            self.path, review, "SIMULATION_PREPARED", timestamp=NOW,
        )
        with sqlite3.connect(self.path) as conn:
            for sql in (
                "UPDATE power_control_simulation_event SET occurred_at=1",
                "DELETE FROM power_control_simulation_event",
            ):
                with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(sql)
                conn.rollback()
        self.assertEqual(self.events(), [("SIMULATION_PREPARED", None)])

    def test_bad_review_cannot_create_events(self):
        self.review(physical=False)
        with self.assertRaises(PowerAuditError):
            append_simulation_event(
                self.path, 1, "SIMULATION_PREPARED", timestamp=NOW,
            )

    def test_event_failure_does_not_claim_mock_success(self):
        review = self.review()
        os.chmod(self.root, 0o750)
        try:
            with self.assertRaises(PowerAuditError):
                append_simulation_event(
                    self.path, review, "SIMULATION_PREPARED", timestamp=NOW,
                )
        finally:
            os.chmod(self.root, 0o700)
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT name FROM sqlite_master WHERE name='power_control_simulation_event'"
                ).fetchall(), [],
            )


if __name__ == "__main__":
    unittest.main()
