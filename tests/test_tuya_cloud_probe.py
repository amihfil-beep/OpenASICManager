"""Offline regression tests for interactive Tuya status probe.

No network, SDK installation or actual hardware is involved.
"""

import unittest

from scripts.tuya_cloud_probe import (
    TUYA_ENDPOINTS,
    TuyaProbeError,
    read_status,
    sanitize_data_points,
    validate_device_id,
)


class FakeApi:
    def __init__(self, endpoint, access_id, access_secret):
        self.endpoint = endpoint
        self.access_id = access_id
        self.access_secret = access_secret
        self.paths = []
        self.post_calls = 0
        self.token_response = {"success": True}
        self.status_response = {
            "success": True,
            "result": [
                {"code": "switch", "value": True},
                {"code": "cur_voltage", "value": 2426},
                {"code": "cur_power", "value": 56},
                {"code": "add_ele", "value": "44.86"},
            ],
        }

    def connect(self):
        return self.token_response

    def get(self, path):
        self.paths.append(path)
        return self.status_response

    def post(self, path, body):
        self.post_calls += 1
        raise AssertionError("Physical relay control forbidden")


class TuyaCloudProbeTests(unittest.TestCase):
    def setUp(self):
        self.client = None

    def factory(self, endpoint, access_id, access_secret):
        self.client = FakeApi(endpoint, access_id, access_secret)
        return self.client

    def request(self, region="central-europe", device_id="deviceTest001"):
        return read_status(
            self.factory, region, "clientID", "clientSECRET", device_id
        )

    def test_allowed_regions_use_only_official_https(self):
        for name, endpoint in TUYA_ENDPOINTS.items():
            with self.subTest(name=name):
                self.assertTrue(endpoint.startswith("https://"))
                self.assertNotIn("localhost", endpoint)

    def test_single_get_only_and_no_electrical_command(self):
        rows = self.request()
        self.assertEqual(self.client.paths, [
            "/v1.0/iot-03/devices/deviceTest001/status"
        ])
        self.assertEqual(self.client.post_calls, 0)
        self.assertEqual(self.client.endpoint, TUYA_ENDPOINTS["central-europe"])
        self.assertIn(("switch", True), rows)
        # Raw data are never silently scaled into electrical units.
        self.assertIn(("cur_voltage", 2426), rows)
        self.assertIn(("cur_power", 56), rows)

    def test_rejects_bad_device_ids_without_connecting(self):
        for bad in ("", "a/b", "abc?switch=false", "a" * 129,
                    "x\r\nAuthorization", "abc def"):
            with self.subTest(bad=bad), self.assertRaises(TuyaProbeError):
                self.request(device_id=bad)
            self.assertIsNone(self.client)

    def test_untrusted_region_is_rejected(self):
        with self.assertRaises(TuyaProbeError):
            self.request(region="https://attacker.example")
        self.assertIsNone(self.client)

    def test_credentials_cannot_be_empty(self):
        with self.assertRaises(TuyaProbeError):
            read_status(
                self.factory, "central-europe", "", "secret", "device1"
            )
        self.assertIsNone(self.client)

    def test_sdk_exception_does_not_leak_secrets(self):
        class Broken(FakeApi):
            def get(self, path):
                raise RuntimeError("clientSECRET and access_token leaked")

        def factory(*args):
            return Broken(*args)

        with self.assertRaises(TuyaProbeError) as raised:
            read_status(
                factory, "central-europe",
                "clientID", "clientSECRET", "device1"
            )
        self.assertNotIn("clientSECRET", str(raised.exception))
        self.assertNotIn("access_token", str(raised.exception))

    def test_api_error_carries_only_safe_code(self):
        client = FakeApi("https://openapi.tuyaeu.com", "id", "secret")
        client.status_response = {
            "success": False,
            "code": "1106",
            "msg": "SECRET /tmp/local_key",
        }
        with self.assertRaises(TuyaProbeError) as raised:
            read_status(
                lambda *args: client, "central-europe",
                "id", "secret", "device1",
            )
        self.assertIn("1106", str(raised.exception))
        self.assertNotIn("SECRET", str(raised.exception))

    def test_login_failure_is_safe(self):
        client = FakeApi("https://openapi.tuyaeu.com", "id", "secret")
        client.token_response = {
            "success": False,
            "code": "1010",
            "msg": "secret leaked",
        }
        with self.assertRaises(TuyaProbeError) as raised:
            read_status(
                lambda *args: client, "central-europe",
                "id", "secret", "device1",
            )
        self.assertIn("1010", str(raised.exception))
        self.assertNotIn("secret leaked", str(raised.exception))

    def test_invalid_result_is_not_assumed_off(self):
        with self.assertRaises(TuyaProbeError):
            sanitize_data_points(None)
        with self.assertRaises(TuyaProbeError):
            sanitize_data_points({"switch": False})

    def test_sanitization_omits_non_scalar_and_control_codes(self):
        rows = sanitize_data_points([
            {"code": "switch", "value": False},
            {"code": "hack\nheader", "value": "x"},
            {"code": "dps_1", "value": {"local_key": "SECRET"}},
            {"code": "status", "value": "a\x1b[31m"},
        ])
        self.assertEqual(rows[0], ("switch", False))
        self.assertEqual(rows[1], ("dps_1", "[non-scalar/long value omitted]"))
        self.assertEqual(rows[2], ("status", "[non-scalar/long value omitted]"))

    def test_device_ids_are_alphanumeric_and_delimited(self):
        self.assertEqual(validate_device_id("Tuya-device_12"), "Tuya-device_12")


if __name__ == "__main__":
    unittest.main()
