"""Post-command manual reconciliation policy: test-only, no Tuya sender."""
from pathlib import Path
import unittest

from power_devices.reconciliation_policy import review_manual_reconciliation
from power_devices.sy1_telemetry import normalize_sy1_status


def telemetry(*, on, fault=0, online=None):
    rows = [
        {"code": "switch", "value": on},
        {"code": "cur_current", "value": 41},
        {"code": "cur_voltage", "value": 2451},
        {"code": "cur_power", "value": 59},
        {"code": "fault", "value": fault},
    ]
    if online is not None:
        rows.append({"code": "online_state", "value": online})
    return normalize_sy1_status(rows)


class ReconciliationPolicyTests(unittest.TestCase):
    def setUp(self):
        self.base = dict(
            circuit="1.1",
            miner_id=5,
            miner_ip="192.168.1.81",
            action="OFF",
            journal_state="AWAITING_RECONCILIATION",
            journal_outcome="UNKNOWN",
            telemetry=telemetry(on=False),
            cloud_online=True,
            observed_at=1005,
            now=1007,
            onsite_observer_confirmed=True,
            operator_confirmed=True,
            miner_reachable=False,
            miner_control_jobs=0,
        )

    def review(self, **changes):
        args = dict(self.base)
        args.update(changes)
        return review_manual_reconciliation(**args)

    def test_unknown_off_requires_independent_evidence_but_never_dispatches(self):
        result = self.review()
        self.assertEqual(result.decision, "MANUAL_REVIEW_READY")
        self.assertTrue(result.can_record_manual_reconciliation)
        self.assertFalse(result.dispatchable)
        self.assertFalse(result.electrical_command_sent)

    def test_reported_target_still_requires_onsite_signoff(self):
        result = self.review(
            journal_outcome="REPORTED_TARGET",
            onsite_observer_confirmed=False,
        )
        self.assertEqual(result.decision, "KEEP_LOCKED")
        self.assertIn(
            "INDEPENDENT_ONSITE_OBSERVATION_REQUIRED", result.reason_codes,
        )

    def test_unknown_on_needs_asic_reachable(self):
        locked = self.review(
            action="ON", telemetry=telemetry(on=True),
            miner_reachable=False,
        )
        self.assertIn("MINER_NOT_VERIFIED_REACHABLE_AFTER_ON", locked.reason_codes)
        ready = self.review(
            action="ON", telemetry=telemetry(on=True),
            miner_reachable=True,
        )
        self.assertTrue(ready.can_record_manual_reconciliation)

    def test_stale_get_remains_locked(self):
        result = self.review(observed_at=995)
        self.assertIn("OBSERVATION_STALE", result.reason_codes)

    def test_future_get_remains_locked(self):
        result = self.review(observed_at=1008)
        self.assertIn("OBSERVATION_STALE", result.reason_codes)

    def test_disagreeing_readback_remains_locked(self):
        result = self.review(telemetry=telemetry(on=True))
        self.assertIn("RELAY_REPORTED_STATE_MISMATCH", result.reason_codes)

    def test_rejected_post_without_actual_state_is_not_proof(self):
        result = self.review(
            journal_outcome="REJECTED",
            telemetry=telemetry(on=True),
        )
        self.assertEqual(result.decision, "KEEP_LOCKED")

    def test_fault_missing_or_online_lost_remains_locked(self):
        for changed in (
            {"telemetry": telemetry(on=False, fault=2)},
            {"telemetry": telemetry(on=False, online="offline")},
            {"cloud_online": False},
            {"telemetry": None},
        ):
            with self.subTest(changed=changed):
                self.assertEqual(self.review(**changed).decision, "KEEP_LOCKED")

    def test_absent_independent_human_confirmation_remains_locked(self):
        self.assertEqual(
            self.review(operator_confirmed=False).decision, "KEEP_LOCKED",
        )
        self.assertEqual(
            self.review(onsite_observer_confirmed=False).decision,
            "KEEP_LOCKED",
        )

    def test_wrong_miner_and_jobs_remain_locked(self):
        for changed in (
            {"circuit": "1.2"},
            {"miner_id": 81},
            {"miner_ip": "192.168.1.82"},
            {"miner_control_jobs": 1},
            {"miner_control_jobs": None},
        ):
            with self.subTest(changed=changed):
                self.assertEqual(self.review(**changed).decision, "KEEP_LOCKED")

    def test_incomplete_journal_does_not_unlock(self):
        for state in ("RESERVED", "SEND_STARTED", "UNRESERVED"):
            with self.subTest(state=state):
                self.assertEqual(
                    self.review(journal_state=state).decision, "KEEP_LOCKED",
                )

    def test_policy_has_no_network_or_storage_io(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "app/power_devices/reconciliation_policy.py"
        ).read_text(encoding="utf-8")
        for forbidden in (
            "https_transport", "sqlite3", "urlopen(", "send_once(",
            "requests.post(", "os.open(", "socket.socket(",
        ):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
