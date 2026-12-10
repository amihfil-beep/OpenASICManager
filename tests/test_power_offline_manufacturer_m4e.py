"""M4e offline vendor acceptance, including missing and sensitive circuits."""
import unittest
from module_sdk.power_offline_manufacturer import OfflineCircuitSimulator
from module_sdk.power_storage.repository import PowerLedgerError

IDENTITY = "11111111-1111-4111-8111-111111111111"
SECOND = "22222222-2222-4222-8222-222222222222"

def command(device="1.1", action="OFF", request_id=IDENTITY):
    return {"version": 1, "request_id": request_id,
            "device": device, "action": action, "actor": "asicadmin"}


class OfflineVendorTests(unittest.TestCase):
    def test_sensitive_asic_081_circuit_never_sends_hardware_command(self):
        simulator = OfflineCircuitSimulator(initial={"1.1": "ON"})
        response = simulator.apply_offline(command())
        self.assertEqual(response["previous"], "ON")
        self.assertEqual(response["target"], "OFF")
        self.assertTrue(response["simulation_only"])
        self.assertFalse(response["physical_command_sent"])

    def test_duplicate_uuid_never_processes_twice(self):
        simulator = OfflineCircuitSimulator(initial={"1.1": "ON"})
        first = simulator.apply_offline(command())
        again = simulator.apply_offline(command())
        self.assertEqual(first, again)
        self.assertEqual(len(simulator.events), 1)

    def test_changed_command_with_same_uuid_refused(self):
        simulator = OfflineCircuitSimulator()
        simulator.apply_offline(command())
        with self.assertRaises(PowerLedgerError):
            simulator.apply_offline(command(action="ON"))

    def test_no_physical_circuit_1_15(self):
        simulator = OfflineCircuitSimulator()
        with self.assertRaises(PowerLedgerError):
            simulator.apply_offline(command(device="1.15"))
        self.assertFalse(simulator.events)

    def test_invalid_actor_refused(self):
        simulator = OfflineCircuitSimulator()
        invalid = dict(command(), actor="engineer")
        with self.assertRaises(PowerLedgerError):
            simulator.apply_offline(invalid)

    def test_second_uuid_reaches_offline_already_set(self):
        simulator = OfflineCircuitSimulator(initial={"1.1": "OFF"})
        result = simulator.apply_offline(command(request_id=SECOND))
        self.assertEqual(result["decision"], "ALREADY_SET")
        self.assertFalse(result["physical_command_sent"])

    def test_multiple_circuits_offline_only(self):
        simulator = OfflineCircuitSimulator(initial={"1.1": "ON", "1.30": "OFF"})
        first = simulator.apply_offline(command())
        second = simulator.apply_offline(
            command(device="1.30", action="ON", request_id=SECOND))
        self.assertEqual(len(simulator.events), 2)
        self.assertFalse(first["physical_command_sent"])
        self.assertFalse(second["physical_command_sent"])


if __name__ == "__main__":
    unittest.main()
