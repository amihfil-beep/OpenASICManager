"""SY1 pre-dispatch observation checks cannot send electricity."""
import unittest

from power_devices.sy1_telemetry import normalize_sy1_status
from power_devices.sy1_observation_gate import review_sy1_observation


LIVE_LIKE_ROWS = [
    {"code": "switch", "value": True},
    {"code": "cur_voltage", "value": 2451},
    {"code": "cur_current", "value": 41},
    {"code": "cur_power", "value": 59},
    {"code": "fault", "value": 0},
]


class SY1ObservationGateTests(unittest.TestCase):
    def review(self, *, rows=None, **changes):
        args = {
            "telemetry": normalize_sy1_status(
                LIVE_LIKE_ROWS if rows is None else rows,
            ),
            "requested_action": "OFF",
            "observed_at": 1000,
            "now": 1005,
            "cloud_online": True,
            "miner_ip": "192.168.1.81",
            "miner_active_jobs": 0,
        }
        args.update(changes)
        return review_sy1_observation(**args)

    def test_confirmed_telemetry_never_dispatches(self):
        result = self.review()
        self.assertEqual(result.decision, "BLOCKED")
        self.assertEqual(
            result.reason_codes,
            ("INDEPENDENT_DISPATCH_AUTHORIZATION_NOT_IMPLEMENTED",),
        )
        self.assertFalse(result.dispatchable)
        self.assertFalse(result.electrical_command_sent)

    def test_observation_older_than_ten_seconds_denied(self):
        value = self.review(now=1011)
        self.assertIn("CLOUD_STATUS_OBSERVATION_STALE", value.reason_codes)

    def test_future_observation_denied(self):
        value = self.review(now=999)
        self.assertIn("CLOUD_STATUS_OBSERVATION_STALE", value.reason_codes)

    def test_asic_job_must_be_clear(self):
        value = self.review(miner_active_jobs=1)
        self.assertIn("ASIC_HAS_ACTIVE_CONTROL_JOBS", value.reason_codes)

    def test_device_offline_denied(self):
        value = self.review(cloud_online=False)
        self.assertIn("DEVICE_NOT_CONFIRMED_ONLINE", value.reason_codes)

    def test_any_fault_denied(self):
        rows = [
            {**row, "value": 1} if row["code"] == "fault" else row
            for row in LIVE_LIKE_ROWS
        ]
        value = self.review(rows=rows)
        self.assertIn("DEVICE_REPORTS_ELECTRICAL_FAULT", value.reason_codes)

    def test_fault_status_missing_denied(self):
        value = self.review(
            rows=[row for row in LIVE_LIKE_ROWS if row["code"] != "fault"],
        )
        self.assertIn("DEVICE_FAULT_STATUS_MISSING", value.reason_codes)

    def test_wrong_prestate_denied(self):
        value = self.review(requested_action="ON")
        self.assertIn("RELAY_PRESTATE_MISMATCH", value.reason_codes)

    def test_wrong_miner_ip_denied(self):
        value = self.review(miner_ip="192.168.1.82")
        self.assertIn("MINER_MAPPING_NOT_VERIFIED", value.reason_codes)

    def test_boolean_job_count_rejected(self):
        value = self.review(miner_active_jobs=False)
        self.assertIn("ASIC_JOB_CHECK_UNAVAILABLE", value.reason_codes)


if __name__ == "__main__":
    unittest.main()
