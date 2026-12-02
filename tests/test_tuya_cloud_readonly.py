"""Tuya Cloud read-only prototype: synthetic responses, no network."""

import hashlib
import hmac
import unittest

from power_devices.tuya_cloud import (
    BULK_STATUS_PATH,
    EMPTY_BODY_SHA256,
    ENDPOINTS,
    ReadOnlyTuyaCloud,
    TOKEN_PATH,
    TuyaCloudError,
    normalized_status,
    sign_get,
    validate_device_id,
)


DEVICE_ID = "bf87a4ff11223344abcd"
DEVICE_2 = "bf87a4ff11223344abce"


class ReadOnlyCloudTests(unittest.TestCase):
    def test_signature_matches_official_get_canonical(self):
        timestamp = "1796210000000"
        nonce = "abcdef123456"
        path = "/v1.0/token?grant_type=1"
        canonical = "GET\n" + EMPTY_BODY_SHA256 + "\n\n" + path
        signature_payload = "exampleID" + timestamp + nonce + canonical
        expected = hmac.new(
            b"exampleSecret",
            signature_payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest().upper()
        self.assertEqual(
            sign_get("exampleID", "exampleSecret", path, timestamp, nonce),
            expected,
        )
        with_token = "exampleID" + "tokenValue" + timestamp + nonce + canonical
        expected_with_token = hmac.new(
            b"exampleSecret",
            with_token.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest().upper()
        self.assertEqual(
            sign_get(
                "exampleID", "exampleSecret", path, timestamp, nonce,
                "tokenValue",
            ),
            expected_with_token,
        )

    def test_invalid_data_center_or_credentials_rejected(self):
        for region in ("", "evil.example", "https://evil.example", "eu"):
            with self.subTest(region=region), self.assertRaises(ValueError):
                ReadOnlyTuyaCloud(region, "id", "secret")
        with self.assertRaises(ValueError):
            ReadOnlyTuyaCloud("central-europe", "", "secret")
        with self.assertRaises(ValueError):
            ReadOnlyTuyaCloud("central-europe", "id", "")

    def test_endpoints_are_https_and_explicit(self):
        self.assertGreaterEqual(len(ENDPOINTS), 5)
        for endpoint in ENDPOINTS.values():
            self.assertTrue(endpoint.startswith("https://"))
            self.assertNotIn("localhost", endpoint)

    def test_reject_injection_in_device_id(self):
        for value in ("", "x", "../../commands", "1?relay=on",
                      "a/b/cdefg", "device id", "a" * 129):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_device_id(value)

    def test_read_only_request_sequence(self):
        calls = []

        def fake_json(url, headers):
            calls.append((url, dict(headers)))
            if url.endswith(TOKEN_PATH):
                self.assertNotIn("access_token", headers)
                return {
                    "success": True,
                    "result": {"access_token": "private-token"},
                }
            self.assertEqual(headers["access_token"], "private-token")
            return {
                "success": True,
                "result": [
                    {"code": "switch_1", "value": True},
                    {"code": "cur_voltage", "value": 2426},
                    {"code": "cur_power", "value": 56},
                    {"code": "private_url", "value": "http://secret"},
                    {"code": "other", "value": {"serial": "hidden"}},
                ],
            }

        client = ReadOnlyTuyaCloud(
            "central-europe", "exampleID", "exampleSecret",
            request_json=fake_json,
        )
        rows = client.get_device_status(DEVICE_ID)
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[0][0].endswith(TOKEN_PATH))
        self.assertTrue(calls[1][0].endswith(f"/devices/{DEVICE_ID}/status"))
        self.assertTrue(all("/commands" not in url for url, _ in calls))
        self.assertEqual(rows[0]["value"], True)
        self.assertEqual(rows[1]["value"], 2426)
        self.assertEqual(rows[2]["type"], "number_unscaled")
        self.assertIsNone(rows[3]["value"])
        self.assertIsNone(rows[4]["value"])
        self.assertNotIn("private-token", str(rows))
        self.assertNotIn("exampleSecret", str(rows))

    def test_errors_are_sanitized(self):
        cloud = ReadOnlyTuyaCloud(
            "western-europe", "exampleID", "exampleSecret",
            request_json=lambda url, headers: {
                "success": False,
                "code": 1106,
                "msg": "secret text should never appear",
            },
        )
        with self.assertRaises(TuyaCloudError) as raised:
            cloud.get_token()
        self.assertEqual(
            str(raised.exception),
            "Tuya API rejected request (code 1106)",
        )

    def test_primitive_values_not_mislabeled_as_physical_units(self):
        status = normalized_status([
            {"code": "cur_voltage", "value": 2426},
            {"code": "cur_power", "value": 56},
            {"code": "switch_1", "value": False},
            {"code": "code_with_secret", "value": "private device id"},
            {"code": "../escape", "value": True},
            {"code": "nan", "value": float("nan")},
        ])
        self.assertEqual(status[0]["type"], "number_unscaled")
        self.assertEqual(status[1]["value"], 56)
        self.assertEqual(status[2]["value"], False)
        self.assertEqual(status[3]["type"], "string_masked")
        self.assertIsNone(status[3]["value"])
        self.assertEqual(status[4]["code"], "nan")
        self.assertEqual(status[4]["type"], "invalid_number")

    def test_bulk_status_limit_and_id_mapping(self):
        calls = []

        def fake_json(url, headers):
            calls.append(url)
            if url.endswith(TOKEN_PATH):
                return {"success": True, "result": {"access_token": "tok"}}
            self.assertIn("device_ids=", url)
            return {
                "success": True,
                "result": [
                    {"id": DEVICE_ID, "status": [{"code": "switch_1", "value": True}]},
                    {"id": "unrequested", "status": [{"code": "switch_1", "value": False}]},
                    {"id": DEVICE_2, "status": []},
                ],
            }

        cloud = ReadOnlyTuyaCloud(
            "western-europe", "id", "secret", request_json=fake_json,
        )
        result = cloud.get_bulk_status([DEVICE_ID, DEVICE_2])
        self.assertEqual(set(result), {DEVICE_ID, DEVICE_2})
        self.assertEqual(len(calls), 2)
        with self.assertRaises(ValueError):
            cloud.get_bulk_status([DEVICE_ID] * 21)
        with self.assertRaises(ValueError):
            cloud.get_bulk_status([DEVICE_ID, DEVICE_ID])

    def test_no_device_commands_in_source(self):
        from pathlib import Path
        source = (
            Path(__file__).resolve().parents[1]
            / "app/power_devices/tuya_cloud.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn("method=\"POST\"", source)
        self.assertNotIn("method=\"PUT\"", source)
        self.assertNotIn("method=\"DELETE\"", source)
        self.assertNotIn("/commands", source)


if __name__ == "__main__":
    unittest.main()
