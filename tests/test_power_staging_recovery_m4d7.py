"""M4d/7 recovery tests: all systemctl interactions are fake/injected."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from module_sdk.power_staging_recovery import (
    StagingRecoveryError, inspect_staging_recovery,
    stop_staging_power_for_recovery,
)
from module_sdk.power_storage.staging_activation.repository import (
    StagingActivationLedger,
)
from module_sdk.power_storage.staging_recovery.repository import (
    StagingRecoveryLedger, StagingRecoveryLedgerError,
)
from module_sdk.power_unit_contract import UNIT

DIGEST = "a" * 64
OLD = "b" * 64
OPERATION = "11111111-1111-4111-8111-111111111111"


class FakeSystemctl:
    def __init__(self, *, stop_ok=True):
        self.events = []
        self.stop_ok = stop_ok

    def __call__(self, args, **kwargs):
        self.events.append(tuple(args))
        if args == ["systemctl", "stop", UNIT]:
            return SimpleNamespace(returncode=0 if self.stop_ok else 1)
        raise AssertionError("Unexpected command " + repr(args))


def status(active):
    return SimpleNamespace(eligible=True, active=active,
                           main_pid=3141 if active else 0)


class StagingRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.activation_db = root / "activation.db"
        self.recovery_db = root / "recovery.db"
        self.activation = StagingActivationLedger(self.activation_db)
        self.activation.initialize()
        self.activation.begin(operation_id=OPERATION,
                              candidate_digest=DIGEST, previous_digest=OLD)

    def stop(self, runner, **kwargs):
        return stop_staging_power_for_recovery(
            operation_id=OPERATION, activation_db=self.activation_db,
            recovery_db=self.recovery_db, operator="asicadmin",
            runner=runner, staging_attested=True, dispatch_fenced=True,
            **kwargs
        )

    def test_running_service_stopped_once_and_original_record_kept(self):
        runner = FakeSystemctl()
        with patch("module_sdk.power_staging_recovery.inspect_power_unit",
                   side_effect=[status(True), status(False)]) as inspect:
            result = self.stop(runner)
        self.assertEqual(inspect.call_count, 2)
        self.assertEqual(result["state"], "STOP_VERIFIED")
        self.assertEqual(runner.events, [("systemctl", "stop", UNIT)])
        self.assertEqual(self.activation.get(OPERATION)["state"], "STARTING")
        self.assertFalse(result["previous_version_started"])
        self.assertFalse(result["hardware_dispatch"])

    def test_already_inactive_requires_no_stop(self):
        runner = FakeSystemctl()
        with patch("module_sdk.power_staging_recovery.inspect_power_unit",
                   side_effect=[status(False), status(False)]):
            result = self.stop(runner)
        self.assertEqual(result["state"], "STOP_VERIFIED")
        self.assertEqual(runner.events, [])

    def test_failed_stop_is_uncertain(self):
        runner = FakeSystemctl(stop_ok=False)
        with patch("module_sdk.power_staging_recovery.inspect_power_unit",
                   return_value=status(True)):
            result = self.stop(runner)
        self.assertEqual(result["state"], "MANUAL_REVIEW")
        self.assertFalse(result["stopped_verified"])
        self.assertEqual(len(runner.events), 1)

    def test_still_running_after_acknowledged_stop_requires_review(self):
        runner = FakeSystemctl()
        with patch("module_sdk.power_staging_recovery.inspect_power_unit",
                   side_effect=[status(True), status(True)]):
            result = self.stop(runner)
        self.assertEqual(result["state"], "MANUAL_REVIEW")

    def test_recovery_cannot_be_replayed(self):
        runner = FakeSystemctl()
        with patch("module_sdk.power_staging_recovery.inspect_power_unit",
                   return_value=status(False)):
            self.stop(runner)
            with self.assertRaises(StagingRecoveryLedgerError):
                self.stop(runner)
        self.assertEqual(runner.events, [])

    def test_crashed_recovery_remains_fenced(self):
        journal = StagingRecoveryLedger(self.recovery_db)
        journal.initialize()
        journal.begin(operation_id=OPERATION, activation_state="STARTING",
                      candidate_digest=DIGEST, operator="asicadmin",
                      observed_pid=3141)
        with patch("module_sdk.power_staging_recovery.inspect_power_unit",
                   return_value=status(True)):
            with self.assertRaises(StagingRecoveryLedgerError):
                self.stop(FakeSystemctl())
        self.assertEqual(journal.get(OPERATION)["state"], "STOP_PENDING")

    def test_untrusted_unit_refused_before_journal(self):
        with patch("module_sdk.power_staging_recovery.inspect_power_unit",
                   return_value=SimpleNamespace(
                       eligible=False, active=True, main_pid=3141
                   )):
            with self.assertRaises(StagingRecoveryError):
                self.stop(FakeSystemctl())
        self.assertFalse(self.recovery_db.exists())

    def test_invalid_fence_denied_before_inspection(self):
        runner = FakeSystemctl()
        with patch("module_sdk.power_staging_recovery.inspect_power_unit") as inspect:
            with self.assertRaises(StagingRecoveryError):
                stop_staging_power_for_recovery(
                    operation_id=OPERATION, activation_db=self.activation_db,
                    recovery_db=self.recovery_db, operator="asicadmin",
                    runner=runner, staging_attested=False,
                    dispatch_fenced=True
                )
            inspect.assert_not_called()
        self.assertFalse(self.recovery_db.exists())

    def test_read_only_inspection_records_no_changes(self):
        runner = FakeSystemctl()
        with patch("module_sdk.power_staging_recovery.inspect_power_unit",
                   return_value=status(True)):
            result = inspect_staging_recovery(
                operation_id=OPERATION, activation_db=self.activation_db,
                runner=runner, operator="asicadmin"
            )
        self.assertEqual(result["action"], "INSPECT_ONLY")
        self.assertTrue(result["service_active"])
        self.assertFalse(self.recovery_db.exists())
        self.assertEqual(runner.events, [])


if __name__ == "__main__":
    unittest.main()
