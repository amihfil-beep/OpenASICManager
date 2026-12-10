"""M4d/6: staging systemd integration tests with an injected fake runner."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from module_sdk.power_staging_activation import (
    StagingPowerActivationError, activate_staging_power,
)
from module_sdk.power_storage.staging_activation.repository import (
    StagingActivationLedger, StagingActivationLedgerError,
)
from module_sdk.power_storage.version_selection.repository import (
    VersionSelectionLedger,
)

A, B = "a" * 64, "b" * 64


def trusted(digest):
    return {"digest": digest, "module_id": "org.openasicmanager.power",
            "runtime_verified": True}


class FakeRunner:
    """No systemd subprocesses or network operations are invoked."""
    def __init__(self, *, start_rc=0):
        self.start_rc = start_rc
        self.actions = []

    def __call__(self, args, **kwargs):
        self.actions.append(tuple(args))
        if args == ["systemctl", "start", "openasicmanager-module-power.service"]:
            return SimpleNamespace(returncode=self.start_rc)
        raise AssertionError("Unexpected command: " + repr(args))


class PowerStagingActivationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.selection_db = Path(self.temp.name) / "selection.sqlite3"
        self.activation_db = Path(self.temp.name) / "activation.sqlite3"
        self.selection = VersionSelectionLedger(self.selection_db)
        self.selection.initialize()
        self.operation = self.selection.propose(
            slug="power", candidate_digest=B, current_digest=A,
            operator="asicadmin",
        )["operation_id"]

    def invoke(self, *, runner=None, readiness=None,
               staging_attested=True, dispatch_fenced=True,
               operator="asicadmin", approved_digest=B):
        return activate_staging_power(
            operation_id=self.operation, selection_db=self.selection_db,
            activation_db=self.activation_db, exec_root=self.temp.name,
            module_gid=1000, approved_digest=approved_digest,
            staging_attested=staging_attested, dispatch_fenced=dispatch_fenced,
            runner=runner if runner is not None else FakeRunner(),
            readiness=readiness if readiness is not None else lambda digest, pid: True,
            operator=operator,
        )

    def run_case(self, runner=None, health=True):
        runner = runner if runner is not None else FakeRunner()
        stopped = SimpleNamespace(eligible=True, active=False, main_pid=0)
        started = SimpleNamespace(eligible=True, active=True, main_pid=3141)
        with patch("module_sdk.power_staging_activation.verify_power_runtime",
                   side_effect=[trusted(B), trusted(A)]), patch(
                   "module_sdk.power_staging_activation.require_stopped_and_pinned",
                   return_value=stopped), patch(
                   "module_sdk.power_staging_activation.inspect_power_unit",
                   return_value=started):
            return self.invoke(runner=runner,
                               readiness=lambda digest, pid: health)

    def test_pinned_success_is_ready_but_never_enables_dispatch(self):
        runner = FakeRunner()
        result = self.run_case(runner)
        self.assertEqual(result["state"], "READY")
        self.assertEqual(result["main_pid"], 3141)
        self.assertEqual(runner.actions,
                         [("systemctl", "start", "openasicmanager-module-power.service")])
        self.assertFalse(result["hardware_dispatch"])
        self.assertFalse(result["production_version_changed"])
        self.assertFalse(result["automatic_retry"])
        self.assertEqual(self.selection.get("power")["state"], "STAGED")
        self.assertEqual(StagingActivationLedger(self.activation_db).get(
            self.operation)["state"], "READY")

    def test_health_failure_is_manual_recovery_without_autostop(self):
        runner = FakeRunner()
        result = self.run_case(runner, health=False)
        self.assertEqual(result["state"], "RECOVERY_REQUIRED")
        self.assertEqual(len(runner.actions), 1)
        self.assertFalse(result["automatic_rollback"])

    def test_systemd_start_error_records_uncertainty(self):
        runner = FakeRunner(start_rc=1)
        result = self.run_case(runner)
        self.assertEqual(result["state"], "RECOVERY_REQUIRED")
        self.assertEqual(len(runner.actions), 1)

    def test_duplicate_attempt_blocked_after_success(self):
        self.run_case()
        with self.assertRaises(StagingActivationLedgerError):
            self.run_case()

    def test_interrupted_attempt_blocks_restart(self):
        journal = StagingActivationLedger(self.activation_db)
        journal.initialize()
        journal.begin(operation_id=self.operation,
                      candidate_digest=B, previous_digest=A)
        self.assertEqual(journal.get(self.operation)["state"], "STARTING")
        with self.assertRaises(StagingActivationLedgerError):
            self.run_case()

    def test_false_authority_rejected_without_writing(self):
        with patch("module_sdk.power_staging_activation.verify_power_runtime") as verify:
            with self.assertRaises(StagingPowerActivationError):
                self.invoke(staging_attested=False)
            with self.assertRaises(StagingPowerActivationError):
                self.invoke(dispatch_fenced=False)
            with self.assertRaises(StagingPowerActivationError):
                self.invoke(operator="operator")
            verify.assert_not_called()
        self.assertFalse(self.activation_db.exists())

    def test_unmatched_digest_does_not_run(self):
        with patch("module_sdk.power_staging_activation.verify_power_runtime") as verify:
            with self.assertRaises(StagingPowerActivationError):
                self.invoke(approved_digest=A)
            verify.assert_not_called()

    def test_uncertain_version_proposal_denied(self):
        self.selection.mark_uncertain(
            slug="power", operation_id=self.operation, operator="asicadmin"
        )
        with self.assertRaises(StagingPowerActivationError):
            self.invoke()
        self.assertFalse(self.activation_db.exists())

    def test_wrong_rollback_module_identity_denied(self):
        runner = FakeRunner()
        with patch("module_sdk.power_staging_activation.verify_power_runtime",
                   side_effect=[trusted(B), dict(trusted(A), module_id="org.other")]):
            with self.assertRaises(StagingPowerActivationError):
                self.invoke(runner=runner)
        self.assertEqual(runner.actions, [])
        self.assertFalse(self.activation_db.exists())


if __name__ == "__main__":
    unittest.main()
