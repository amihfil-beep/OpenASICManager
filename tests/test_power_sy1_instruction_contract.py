"""Tuya SY1 instruction contract: offline-only, no device credentials.

This contract is based on the observed Standard Instruction Set for the
SY1 WiFi switch with metering. Other DPs are never power actions.
"""
import unittest

from power_devices.control_protocol import encode_boolean_switch_command
from power_devices.command_transport import interpret_switch_readback


SY1_INSTRUCTIONS = {
    "switch": ("Boolean", {True, False}),
    "countdown_1": ("Integer", (0, 86400)),
    "relay_status": ("Enum", {"power_off", "power_on", "last"}),
    "light_mode": ("Enum", {"relay", "pos", "none", "on"}),
    "child_lock": ("Boolean", {True, False}),
    "cycle_time": ("String", 255),
    "online_state": ("Enum", {"online", "offline"}),
}


class SY1OfflineContractTests(unittest.TestCase):
    def test_only_switch_is_a_power_instruction(self):
        for on, expected in (
            (True, b'{"commands":[{"code":"switch","value":true}]}'),
            (False, b'{"commands":[{"code":"switch","value":false}]}'),
        ):
            with self.subTest(on=on):
                result = encode_boolean_switch_command(on)
                self.assertEqual(result, expected)
                for other in SY1_INSTRUCTIONS.keys() - {"switch"}:
                    self.assertNotIn(other.encode("ascii"), result)

    def test_different_relay_configuration_is_not_switch_state(self):
        # relay_status describes the behavior on restoring mains power;
        # it is NOT live contact state.
        rows = [{"code": "relay_status", "value": "last"}]
        self.assertEqual(interpret_switch_readback(rows, False), "UNKNOWN")
        self.assertEqual(interpret_switch_readback(rows, True), "UNKNOWN")

    def test_online_state_is_not_live_relay_state(self):
        self.assertEqual(
            interpret_switch_readback(
                [{"code": "online_state", "value": "online"}], True,
            ), "UNKNOWN",
        )

    def test_only_one_boolean_switch_status_may_count_as_readback(self):
        self.assertEqual(
            interpret_switch_readback(
                [{"code": "switch", "value": True}], True,
            ), "REPORTED_TARGET",
        )
        for status in (
            [{"code": "switch", "value": 1}],
            [{"code": "switch", "value": "true"}],
            [{"code": "switch", "value": True},
             {"code": "switch", "value": False}],
            [{"code": "child_lock", "value": False}],
        ):
            with self.subTest(status=status):
                self.assertEqual(
                    interpret_switch_readback(status, True), "UNKNOWN",
                )

    def test_default_no_actual_electrical_command(self):
        from power_devices.command_transport import (
            DisabledTuyaCommandTransport, PowerTransportError,
        )
        with self.assertRaises(PowerTransportError):
            DisabledTuyaCommandTransport().send_once(
                {"commands": [{"code": "switch", "value": False}]},
            )


if __name__ == "__main__":
    unittest.main()
