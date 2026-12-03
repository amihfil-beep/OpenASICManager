"""Offline-only single breaker safety policy and durable audit tests."""
from dataclasses import replace
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from power_devices.control_safety import (
    PowerIntent, SafetyEvidence, review_power_intent,
)
from power_devices.control_audit import (
    PowerAuditError, record_control_review,
)


NOW = 1796210000
REQUEST_KEY = "a" * 32


def intent(**changes):
    base = PowerIntent(
        request_key=REQUEST_KEY,
        actor="WEB:asicadmin",
        label="1.1",
        desired_on=False,
        observed_state="ON",
        observed_at=NOW - 5,
        confirmation="ОТКЛЮЧИТЬ ПИТАНИЕ 1.1",
    )
    return replace(base, **changes)


def evidence(**changes):
    base = SafetyEvidence(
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
    return replace(base, **changes)


class PowerSafetyTests(unittest.TestCase):
    def test_all_conditions_only_make_a_review_never_dispatch(self):
        result = review_power_intent(intent(), evidence(), now=NOW)
        self.assertEqual(result["decision"], "REVIEW_ONLY")
        self.assertEqual(result["reason_codes"], [])
        self.assertTrue(result["evidence_complete"])
        self.assertFalse(result["dispatchable"])
        self.assertFalse(result["control_enabled"])
        self.assertFalse(result["electrical_command_sent"])

    def test_every_missing_safety_assertion_blocks(self):
        for field in SafetyEvidence.__dataclass_fields__:
            with self.subTest(field=field):
                result = review_power_intent(
                    intent(), evidence(**{field: False}), now=NOW,
                )
                self.assertEqual(result["decision"], "BLOCKED")
                self.assertNotEqual(result["reason_codes"], [])
                self.assertFalse(result["dispatchable"])

    def test_unknown_actor_and_header_only_actor_deny(self):
        for actor in ("LOCAL", "WEB:operator", "WEB:asicadmin\nadmin"):
            with self.subTest(actor=actor):
                if "\n" in actor:
                    with self.assertRaises(ValueError):
                        review_power_intent(intent(actor=actor), evidence(), now=NOW)
                else:
                    result = review_power_intent(intent(actor=actor), evidence(), now=NOW)
                    self.assertIn("ADMIN_IDENTITY_NOT_VERIFIED", result["reason_codes"])

        result = review_power_intent(
            intent(), evidence(trusted_reverse_proxy=False), now=NOW,
        )
        self.assertIn("ADMIN_IDENTITY_NOT_VERIFIED", result["reason_codes"])

    def test_no_physical_mapping_always_blocks(self):
        result = review_power_intent(
            intent(), evidence(physical_mapping_verified=False), now=NOW,
        )
        self.assertIn("PHYSICAL_MAPPING_NOT_VERIFIED", result["reason_codes"])

    def test_no_machine_mining_fabricated_data_is_ever_accepted(self):
        bad = review_power_intent(
            intent(),
            evidence(no_active_asic_jobs=False, downstream_safe_to_switch=False),
            now=NOW,
        )
        self.assertIn("ASIC_CONTROL_JOBS_NOT_CLEARED", bad["reason_codes"])
        self.assertIn("DOWNSTREAM_LOAD_NOT_CLEARED", bad["reason_codes"])

    def test_stale_and_future_cloud_state_block(self):
        for observed_at in (NOW - 31, NOW + 3):
            with self.subTest(observed_at=observed_at):
                result = review_power_intent(
                    intent(observed_at=observed_at), evidence(), now=NOW,
                )
                self.assertIn("LIVE_STATUS_NOT_FRESH", result["reason_codes"])

    def test_stale_three_hour_dashboard_cache_is_insufficient_for_control(self):
        result = review_power_intent(
            intent(observed_at=NOW - 7200), evidence(), now=NOW,
        )
        self.assertEqual(result["decision"], "BLOCKED")
        self.assertFalse(result["dispatchable"])

    def test_unknown_and_noop_cloud_state_block(self):
        for state in ("UNKNOWN", "OFF"):
            with self.subTest(state=state):
                result = review_power_intent(
                    intent(observed_state=state), evidence(), now=NOW,
                )
                self.assertEqual(result["decision"], "BLOCKED")

    def test_positive_switch_action_requires_distinct_confirmation(self):
        switched_on = intent(
            desired_on=True,
            observed_state="OFF",
            confirmation="ВКЛЮЧИТЬ ПИТАНИЕ 1.1",
        )
        result = review_power_intent(switched_on, evidence(), now=NOW)
        self.assertEqual(result["decision"], "REVIEW_ONLY")
        missing = review_power_intent(
            replace(switched_on, confirmation="ОТКЛЮЧИТЬ ПИТАНИЕ 1.1"),
            evidence(), now=NOW,
        )
        self.assertIn("EXPLICIT_CONFIRMATION_MISSING", missing["reason_codes"])

    def test_outside_location_and_missing_number_forbidden(self):
        for name in (
            "1.0", "1.31", "1.01", "BNS/SH-3/16A/WIFI",
            "Входная дверь алварус 23", "1.1/commands",
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                review_power_intent(intent(label=name), evidence(), now=NOW)

    def test_strict_booleans_and_unique_request_identifier(self):
        for val in (1, 0, "false", None):
            with self.subTest(desired_on=val), self.assertRaises(ValueError):
                review_power_intent(intent(desired_on=val), evidence(), now=NOW)
        for key in ("", "b"*31, "A"*32, "b"*33, "x" * 32):
            with self.subTest(key=key), self.assertRaises(ValueError):
                review_power_intent(intent(request_key=key), evidence(), now=NOW)
        with self.assertRaises(ValueError):
            review_power_intent(
                intent(), evidence(device_online="true"), now=NOW,
            )


class PowerAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        os.chmod(self.root, 0o700)
        self.path = self.root / "power-control-audit.sqlite3"

    def tearDown(self):
        self.temp.cleanup()

    def test_record_private_failure_before_any_dispatch(self):
        result = record_control_review(
            self.path, intent(), evidence(physical_mapping_verified=False),
            now=NOW,
        )
        self.assertEqual(result["decision"], "BLOCKED")
        self.assertTrue(result["audit_persisted"])
        self.assertFalse(result["dispatchable"])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        with sqlite3.connect(self.path) as conn:
            rows = conn.execute("""
                SELECT actor,circuit_label,desired_state,decision,
                       reason_codes,dispatch_attempted,request_hash
                  FROM power_control_review
            """).fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][:4], (
            "WEB:asicadmin", "1.1", "OFF", "BLOCKED",
        ))
        self.assertEqual(rows[0][5], 0)
        self.assertEqual(len(rows[0][6]), 64)
        self.assertNotIn(REQUEST_KEY, str(rows))
        self.assertNotIn("192.168.", str(rows))
        self.assertIn("PHYSICAL_MAPPING_NOT_VERIFIED", rows[0][4])

    def test_review_only_is_not_power_executed(self):
        result = record_control_review(
            self.path, intent(), evidence(), now=NOW,
        )
        self.assertEqual(result["decision"], "REVIEW_ONLY")
        self.assertFalse(result["control_enabled"])
        self.assertFalse(result["electrical_command_sent"])
        with sqlite3.connect(self.path) as conn:
            row = conn.execute(
                "SELECT dispatch_attempted FROM power_control_review"
            ).fetchone()
        self.assertEqual(row, (0,))

    def test_committed_power_audit_records_cannot_be_updated_or_deleted(self):
        record_control_review(self.path, intent(), evidence(), now=NOW)
        with sqlite3.connect(self.path) as conn:
            for sql in (
                "UPDATE power_control_review SET decision = 'BLOCKED'",
                "DELETE FROM power_control_review",
            ):
                with self.subTest(sql=sql), self.assertRaises(
                    sqlite3.IntegrityError
                ):
                    conn.execute(sql)
                conn.rollback()
            count = conn.execute(
                "SELECT COUNT(*) FROM power_control_review"
            ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_replay_request_is_denied_not_silently_overwritten(self):
        record_control_review(self.path, intent(), evidence(), now=NOW)
        with self.assertRaisesRegex(PowerAuditError, "write failed"):
            record_control_review(self.path, intent(), evidence(), now=NOW + 1)
        with sqlite3.connect(self.path) as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM power_control_review"
            ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_audit_error_blocks_preflight_result(self):
        os.chmod(self.root, 0o750)
        try:
            with self.assertRaisesRegex(PowerAuditError, "directory"):
                record_control_review(self.path, intent(), evidence(), now=NOW)
        finally:
            os.chmod(self.root, 0o700)
        self.assertFalse(self.path.exists())

    def test_symlink_audit_file_rejected(self):
        other = self.root / "other-file"
        other.write_bytes(b"not-a-database")
        other.chmod(0o600)
        self.path.symlink_to(other)
        with self.assertRaises(PowerAuditError):
            record_control_review(self.path, intent(), evidence(), now=NOW)
        self.assertEqual(other.read_bytes(), b"not-a-database")

    def test_unsafe_permissions_rejected(self):
        self.path.write_bytes(b"")
        self.path.chmod(0o644)
        with self.assertRaisesRegex(PowerAuditError, "permissions"):
            record_control_review(self.path, intent(), evidence(), now=NOW)

    def test_corrupted_database_fail_closed(self):
        self.path.write_bytes(b"NOT SQLITE DB")
        self.path.chmod(0o600)
        with self.assertRaisesRegex(PowerAuditError, "write failed"):
            record_control_review(self.path, intent(), evidence(), now=NOW)

    def test_policy_audit_remains_non_dispatching_when_web_route_exists(self):
        source_root = Path(__file__).resolve().parents[1]
        api = (source_root / "app/api/power_devices.py").read_text(
            encoding="utf-8"
        )
        protocol = (
            source_root / "app/power_devices/control_safety.py"
        ).read_text(encoding="utf-8")
        ledger = (
            source_root / "app/power_devices/control_audit.py"
        ).read_text(encoding="utf-8")
        self.assertEqual(api.count('@router.post('), 1)
        self.assertNotIn('@router.post("/api/power/control/verify-operator")', api)
        self.assertNotIn('@router.post("/api/power/control/preview")', api)
        self.assertIn('@router.post("/api/power/control/execute")', api)
        self.assertNotIn('/commands', api)
        self.assertNotIn("send_boolean_switch", protocol + ledger)
        self.assertNotIn("urlopen(", protocol + ledger)
        self.assertNotIn("command_path(", protocol + ledger)
        self.assertNotIn("get_device_status(", protocol + ledger)


if __name__ == "__main__":
    unittest.main()
