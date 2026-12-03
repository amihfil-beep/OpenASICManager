"""Read-only SY1 telemetry conversion for declared Tuya Status Set."""
import unittest

from power_devices.sy1_telemetry import SY1StatusError, normalize_sy1_status


ROWS = [
    {"code": "switch", "value": True},
    {"code": "cur_current", "value": 6250},
    {"code": "cur_power", "value": 14150},
    {"code": "cur_voltage", "value": 2307},
    {"code": "add_ele", "value": 12345},
    {"code": "online_state", "value": "online"},
    {"code": "fault", "value": 0},
    {"code": "relay_status", "value": "last"},
]


class SY1TelemetryTests(unittest.TestCase):
    def test_scale_from_provided_standard_status_set(self):
        value = normalize_sy1_status(ROWS)
        self.assertEqual(value.relay_reported, "ON")
        self.assertEqual(value.current_a, 6.25)
        self.assertEqual(value.power_w, 1415.0)
        self.assertEqual(value.voltage_v, 230.7)
        self.assertEqual(value.energy_untyped, 12.345)
        self.assertTrue(value.online_reported)
        self.assertEqual(value.fault_bitmap, 0)
        self.assertEqual(value.active_faults, ())
        self.assertFalse(value.physical_contact_verified)

    def test_false_switch_is_off_not_power_off_configuration(self):
        value = normalize_sy1_status([
            {**row, "value": False} if row["code"] == "switch" else row
            for row in ROWS
        ])
        self.assertEqual(value.relay_reported, "OFF")

    def test_duplicate_switch_never_selects_first_value(self):
        with self.assertRaises(SY1StatusError):
            normalize_sy1_status(ROWS + [{"code": "switch", "value": False}])

    def test_configuration_dp_never_substitutes_for_switch(self):
        with self.assertRaises(SY1StatusError):
            normalize_sy1_status([
                row for row in ROWS if row["code"] != "switch"
            ])

    def test_bad_scaling_or_boolean_coercion_rejected(self):
        for code, bad in (
            ("cur_current", True),
            ("cur_current", -1),
            ("cur_power", 1000000),
            ("cur_voltage", 5100),
            ("switch", 1),
            ("fault", 64),
            ("online_state", "disconnected"),
        ):
            with self.subTest(code=code, bad=bad):
                changed = [
                    {**row, "value": bad} if row["code"] == code else row
                    for row in ROWS
                ]
                with self.assertRaises(SY1StatusError):
                    normalize_sy1_status(changed)

    def test_fault_bitmap_decodes_declared_six_bit_labels(self):
        changed = [
            {**row, "value": 0b100101} if row["code"] == "fault" else row
            for row in ROWS
        ]
        value = normalize_sy1_status(changed)
        self.assertEqual(
            value.active_faults, ("ov_cr", "ov_pwr", "ls_pow"),
        )
        self.assertFalse(value.physical_contact_verified)

    def test_optional_energy_missing_does_not_invent_kwh(self):
        result = normalize_sy1_status([
            row for row in ROWS if row["code"] != "add_ele"
        ])
        self.assertIsNone(result.energy_untyped)

    def test_no_network_sender_in_decoder(self):
        import inspect
        from power_devices import sy1_telemetry
        source = inspect.getsource(sy1_telemetry)
        self.assertNotIn("urllib", source)
        self.assertNotIn("requests", source)
        self.assertNotIn("TuyaSingleCommandHTTPS", source)


if __name__ == "__main__":
    unittest.main()
