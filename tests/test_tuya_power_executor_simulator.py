"""Acceptance tests for simulated (never live) Tuya power workflow."""
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from power_devices.control_audit import PowerAuditError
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


def verified_evidence():
    return SafetyEvidence(
        trusted_reverse_proxy=True,
        administrator_verified=True,
        physical_mapping_verified=True,
        onsite_recovery_ready=True,
        maintenance_window_active=True,
        device_online=True,
        unique_boolean_switch_function=True,
        no_active_asic_jobs=True,
        downstream_safe_to_switch=True,
    )


class OfflineExecutorSimulatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.parent = Path(self.temp.name)
        os.chmod(self.parent, 0o700)
        self.path = self.parent / "power-control-audit.sqlite3"

    def tearDown(self):
        self.temp.cleanup()

    def run_scenario(self, scenario, key="e" * 32, evidence=None):
        return simulate_power_workflow(
            self.path, proposal(key),
            verified_evidence() if evidence is None else evidence,
            now=NOW, scenario=scenario,
        )

    def test_all_mock_outcomes_are_non_electrical_and_single_attempt(self):
        outcomes = {
            "confirmed": "SIMULATED_CONFIRMED",
            "rejected": "SIMULATED_REJECTED",
            "timeout": "SIMULATED_UNKNOWN",
            "unchanged": "SIMULATED_STATE_MISMATCH",
            "read_error": "SIMULATED_UNKNOWN",
        }
        for index, (scenario, expected) in enumerate(outcomes.items()):
            with self.subTest(scenario=scenario):
                result = self.run_scenario(scenario, key=f"{index:032x}")
                self.assertEqual(result.decision, "REVIEW_ONLY")
                self.assertEqual(result.outcome, expected)
                self.assertEqual(result.simulated_command_attempts, 1)
                self.assertFalse(result.electrical_command_sent)
                self.assertFalse(result.dispatchable)
                self.assertTrue(result.audit_persisted)
        with sqlite3.connect(self.path) as conn:
            rows = conn.execute(
                "SELECT decision, dispatch_attempted FROM power_control_review"
            ).fetchall()
        self.assertEqual(rows, [("REVIEW_ONLY", 0)] * 5)

    def test_missing_physical_mapping_denies_even_mock_attempt(self):
        result = self.run_scenario("confirmed", evidence=SafetyEvidence())
        self.assertEqual(result.decision, "BLOCKED")
        self.assertEqual(result.outcome, "NOT_ATTEMPTED")
        self.assertEqual(result.simulated_command_attempts, 0)
        self.assertFalse(result.electrical_command_sent)

    def test_audit_failure_prevents_mock_attempt(self):
        os.chmod(self.parent, 0o750)
        try:
            with self.assertRaises(PowerAuditError):
                self.run_scenario("confirmed")
        finally:
            os.chmod(self.parent, 0o700)
        self.assertFalse(self.path.exists())

    def test_replay_request_is_denied(self):
        self.run_scenario("confirmed")
        with self.assertRaises(PowerAuditError):
            self.run_scenario("confirmed")
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM power_control_review").fetchone()[0],
                1,
            )

    def test_no_network_or_real_executor_dependencies(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "app/power_devices/offline_executor_simulator.py"
        ).read_text(encoding="utf-8")
        for marker in ("urllib", "requests", "httpx", "socket", "urlopen",
                       "subprocess", "sign_boolean_switch_post",
                       "command_path(", "device_id", "access_token"):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, source)

    def test_unknown_scenario_denied_without_audit_creation(self):
        with self.assertRaises(ValueError):
            self.run_scenario("live")
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
