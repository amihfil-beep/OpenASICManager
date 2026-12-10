"""M4d/5 regression: no executable code, networking or real systemctl."""
import tempfile
import unittest
from pathlib import Path

from module_sdk.power_activation_simulation import (
    MemoryPowerService, SimulatedActivationError, simulate_power_activation,
)
from module_sdk.power_storage.activation_simulation.repository import (
    PowerSimulationLedger, SimulationLedgerError,
)
from module_sdk.power_storage.version_selection.repository import (
    VersionSelectionLedger,
)

A, B = "a" * 64, "b" * 64


class ActivationSimulationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.selection_db = self.root / "versions.sqlite3"
        self.simulation_db = self.root / "simulations.sqlite3"
        self.selection = VersionSelectionLedger(self.selection_db)
        self.selection.initialize()
        self.proposal = self.selection.propose(
            slug="power", candidate_digest=B, current_digest=A,
            operator="asicadmin",
        )

    def simulate(self, fake=None, operator="asicadmin"):
        return simulate_power_activation(
            operation_id=self.proposal["operation_id"],
            selection_db=self.selection_db,
            simulation_db=self.simulation_db,
            adapter=fake if fake is not None else MemoryPowerService(),
            operator=operator,
        )

    def test_simulation_succeeds_without_switching_active_version(self):
        result = self.simulate()
        self.assertEqual(result["state"], "PASSED")
        self.assertEqual(result["events"], ("FAKE_START", "FAKE_HEALTH"))
        self.assertFalse(result["actual_version_changed"])
        self.assertFalse(result["hardware_dispatch"])
        self.assertEqual(self.selection.get("power")["state"], "STAGED")
        self.assertEqual(self.selection.get("power")["current_digest"], A)

    def test_health_failure_records_recovery_and_stops_fake(self):
        result = self.simulate(MemoryPowerService(health_ok=False))
        self.assertEqual(result["state"], "RECOVERY_REQUIRED")
        self.assertEqual(result["events"], ("FAKE_START", "FAKE_HEALTH", "FAKE_STOP"))
        self.assertEqual(PowerSimulationLedger(self.simulation_db).get(
            self.proposal["operation_id"])["state"], "RECOVERY_REQUIRED")

    def test_start_failure_never_runs_fake_health(self):
        result = self.simulate(MemoryPowerService(start_ok=False))
        self.assertEqual(result["state"], "RECOVERY_REQUIRED")
        self.assertNotIn("FAKE_HEALTH", result["events"])

    def test_stop_failure_remains_uncertain(self):
        result = self.simulate(MemoryPowerService(health_ok=False, stop_ok=False))
        self.assertEqual(result["state"], "RECOVERY_REQUIRED")

    def test_successful_attempt_cannot_be_replayed(self):
        self.simulate()
        with self.assertRaises(SimulationLedgerError):
            self.simulate()

    def test_failed_attempt_cannot_be_replayed(self):
        self.simulate(MemoryPowerService(health_ok=False))
        with self.assertRaises(SimulationLedgerError):
            self.simulate()

    def test_crash_in_running_state_blocks_replay(self):
        journal = PowerSimulationLedger(self.simulation_db)
        journal.initialize()
        journal.begin(operation_id=self.proposal["operation_id"], slug="power",
                      candidate_digest=B)
        self.assertEqual(journal.get(self.proposal["operation_id"])["state"], "RUNNING")
        with self.assertRaises(SimulationLedgerError):
            self.simulate()

    def test_no_external_adapter_allowed(self):
        class ExternalAdapter:
            def start(self):
                raise AssertionError("Should not be called")
            def health(self):
                return True
            def stop(self):
                pass
        with self.assertRaises(SimulatedActivationError):
            self.simulate(ExternalAdapter())
        self.assertFalse(self.simulation_db.exists())

    def test_non_admin_rejected(self):
        with self.assertRaises(SimulatedActivationError):
            self.simulate(operator="operator")
        self.assertFalse(self.simulation_db.exists())

    def test_stale_selection_rejected(self):
        self.selection.mark_uncertain(
            slug="power", operation_id=self.proposal["operation_id"],
            operator="asicadmin",
        )
        with self.assertRaises(SimulatedActivationError):
            self.simulate()
        self.assertFalse(self.simulation_db.exists())

    def test_interrupted_simulation_is_preserved_in_sqlite(self):
        journal = PowerSimulationLedger(self.simulation_db)
        journal.initialize()
        journal.begin(operation_id=self.proposal["operation_id"], slug="power",
                      candidate_digest=B)
        reopened = PowerSimulationLedger(self.simulation_db)
        self.assertEqual(reopened.get(self.proposal["operation_id"])["state"], "RUNNING")


if __name__ == "__main__":
    unittest.main()
