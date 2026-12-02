"""Synthetic tests: 30 Tuya breakers, secrets stripped, GET only."""
import unittest
from urllib.parse import parse_qs, urlsplit

from power_devices.tuya_cloud import ReadOnlyTuyaCloud, TuyaCloudError
from power_devices.tuya_fleet import (
    discover_project_devices,
    normalize_device_record,
    normalized_breaker_status,
    read_project_power_snapshot,
    safe_label,
)

IDS = [f"breakerdevid{i:04d}abc" for i in range(30)]


def raw_inventory(index):
    return {
        "id": IDS[index],
        "name": f"Breaker {index + 1}",
        "customName": f"1.{index + 1}",
        "productId": "breaker_model_2026",
        "category": "dlq",
        "isOnline": index != 2,
        "localKey": "NEVER_EXPOSE_PRIVATE_KEY",
        "uuid": "NEVER_EXPOSE_UUID",
        "lat": "NEVER_EXPOSE_LOCATION",
        "lon": "NEVER_EXPOSE_LOCATION",
        "ip": "NEVER_EXPOSE_PUBLIC_IP",
    }


SPEC = {
    "status": [
        {"code": "switch", "type": "Boolean", "values": "{}"},
        {"code": "cur_voltage", "type": "Integer",
         "values": "{\"scale\":1,\"unit\":\"V\"}"},
        {"code": "cur_power", "type": "Integer",
         "values": "{\"scale\":1,\"unit\":\"W\"}"},
        {"code": "cur_current", "type": "Integer",
         "values": "{\"scale\":0,\"unit\":\"mA\"}"},
        {"code": "add_ele", "type": "Integer",
         "values": "{\"scale\":3}"},
    ],
    "functions": [
        {"code": "switch", "name": "ELECTRICAL_CONTROL_NOT_TO_BE_EXPOSED"}
    ],
}


def status_data():
    return [
        {"code": "switch", "value": True},
        {"code": "cur_voltage", "value": 2398},
        {"code": "cur_current", "value": 42},
        {"code": "cur_power", "value": 55},
        {"code": "add_ele", "value": 2},
        {"code": "fault", "value": 0},
        {"code": "private", "value": "NEVER_EXPOSE_STRING"},
    ]


class FleetDiscoveryTests(unittest.TestCase):
    def make_cloud(self):
        requests = []
        def responder(url, headers):
            requests.append((url, dict(headers)))
            path = urlsplit(url).path
            qs = parse_qs(urlsplit(url).query)
            if path == "/v1.0/token":
                return {"success": True, "result": {"access_token": "private-token"}}
            self.assertEqual(headers.get("access_token"), "private-token")
            if path == "/v2.0/cloud/thing/device":
                self.assertEqual(qs.get("page_size"), ["20"])
                last_id = qs.get("last_id", [None])[0]
                start = 0 if last_id is None else IDS.index(last_id) + 1
                return {
                    "success": True,
                    "result": [raw_inventory(i) for i in range(start, min(start + 20, 30))],
                }
            if path.startswith("/v1.0/iot-03/devices/") and path.endswith("/status"):
                device_id = path.removeprefix(
                    "/v1.0/iot-03/devices/"
                ).removesuffix("/status")
                self.assertIn(device_id, IDS)
                self.assertNotIn("device_ids", qs)
                return {"success": True, "result": status_data()}
            if path.endswith("/specification"):
                return {"success": True, "result": SPEC}
            self.fail("Unexpected path: " + path)
        cloud = ReadOnlyTuyaCloud(
            "central-europe", "access", "secret", request_json=responder,
        )
        return cloud, requests

    def test_inventory_pagination_two_pages_and_security(self):
        cloud, requests = self.make_cloud()
        rows = discover_project_devices(cloud)
        self.assertEqual(len(rows), 30)
        self.assertEqual(rows[0]["name"], "1.1")
        self.assertEqual(rows[-1]["name"], "1.30")
        self.assertEqual(rows[2]["cloud_online"], False)
        text = repr(rows)
        for secret in (
            "NEVER_EXPOSE_PRIVATE_KEY", "NEVER_EXPOSE_UUID",
            "NEVER_EXPOSE_LOCATION", "NEVER_EXPOSE_PUBLIC_IP",
        ):
            self.assertNotIn(secret, text)
        self.assertEqual(len(requests), 3)
        self.assertEqual(
            [urlsplit(request[0]).path for request in requests[1:]],
            ["/v2.0/cloud/thing/device"] * 2,
        )
        # Tuya requires alphabetical query keys for HMAC canonicalization.
        # Regression: the former page_size&last_id order caused live 1004.
        self.assertEqual(
            urlsplit(requests[1][0]).query,
            "page_size=20",
        )
        self.assertEqual(
            urlsplit(requests[2][0]).query,
            f"last_id={IDS[19]}&page_size=20",
        )
        self.assertNotIn(
            f"page_size=20&last_id={IDS[19]}",
            requests[2][0],
        )

    def test_all_30_device_metrics_individual_get_and_calibrated(self):
        cloud, requests = self.make_cloud()
        results = read_project_power_snapshot(cloud, interval_seconds=0)
        self.assertEqual(len(results), 30)
        self.assertTrue(all(x["breaker_candidate"] for x in results))
        self.assertEqual(results[0]["voltage_v"], 239.8)
        self.assertEqual(results[0]["power_w"], 5.5)
        self.assertEqual(results[0]["current_a"], 0.042)
        self.assertEqual(results[0]["relay_reported"], "ON")
        self.assertEqual(results[0]["energy_kwh"], None)
        self.assertEqual(results[2]["relay_reported"], "UNKNOWN")
        self.assertIsNone(results[2]["power_w"])
        self.assertTrue(all(x["control_available"] is False for x in results))
        # One token + 2 inventory pages + 30 individual status GETs
        # + one specification GET (one shared product), with token reuse.
        self.assertEqual(len(requests), 34)
        paths = [urlsplit(x[0]).path for x in requests]
        self.assertEqual(paths.count("/v1.0/token"), 1)
        self.assertEqual(sum(
            p.startswith("/v1.0/iot-03/devices/") and p.endswith("/status")
            for p in paths
        ), 30)
        self.assertNotIn("/v1.0/iot-03/devices/status", paths)
        self.assertEqual(sum(p.endswith("/specification") for p in paths), 1)
        self.assertTrue(all(x["status_read_ok"] for x in results))
        self.assertNotIn("/commands", repr(requests))
        for secret in ("NEVER_EXPOSE_PRIVATE_KEY", "NEVER_EXPOSE_UUID",
                       "NEVER_EXPOSE_LOCATION", "NEVER_EXPOSE_STRING",
                       "ELECTRICAL_CONTROL_NOT_TO_BE_EXPOSED"):
            self.assertNotIn(secret, repr(results))

    def test_one_unavailable_device_is_unknown_and_scan_continues(self):
        cloud, requests = self.make_cloud()
        original = cloud._request_json

        def responder(url, headers):
            if urlsplit(url).path == f"/v1.0/iot-03/devices/{IDS[4]}/status":
                return {"success": False, "code": 1106, "msg": "private"}
            return original(url, headers)

        cloud._request_json = responder
        rows = read_project_power_snapshot(cloud, interval_seconds=0)
        self.assertEqual(len(rows), 30)
        self.assertFalse(rows[4]["status_read_ok"])
        self.assertEqual(rows[4]["relay_reported"], "UNKNOWN")
        self.assertIsNone(rows[4]["power_w"])
        self.assertTrue(rows[5]["status_read_ok"])
        self.assertTrue(all(not row["control_available"] for row in rows))

    def test_signature_failure_fails_closed_immediately(self):
        cloud, requests = self.make_cloud()
        original = cloud._request_json

        def responder(url, headers):
            if urlsplit(url).path == f"/v1.0/iot-03/devices/{IDS[3]}/status":
                return {"success": False, "code": 1004}
            return original(url, headers)

        cloud._request_json = responder
        with self.assertRaisesRegex(TuyaCloudError, "code 1004"):
            read_project_power_snapshot(cloud, interval_seconds=0)
        # No additional device traffic after a signing failure.
        self.assertEqual(
            sum(urlsplit(url).path.endswith("/status") for url, _ in requests), 3
        )

    def test_inventory_scan_rejects_bad_interval(self):
        cloud, _ = self.make_cloud()
        for value in (-1, 1.01):
            with self.assertRaises(ValueError):
                read_project_power_snapshot(cloud, interval_seconds=value)

    def test_offline_never_read_as_relay_off(self):
        schema = [
            {"code": "cur_voltage", "unit": "V", "scale": 1},
            {"code": "cur_power", "unit": "W", "scale": 1},
            {"code": "cur_current", "unit": "mA", "scale": 0},
        ]
        for online in (None, False):
            with self.subTest(online=online):
                row = normalized_breaker_status([
                    {"code": "switch", "value": False},
                    {"code": "cur_voltage", "value": 2398},
                    {"code": "cur_power", "value": 55},
                    {"code": "cur_current", "value": 42},
                ], schema, online)
                self.assertEqual(row["relay_reported"], "UNKNOWN")
                self.assertIsNone(row["voltage_v"])
                self.assertIsNone(row["power_w"])

    def test_missing_unit_and_scale_never_guessed(self):
        row = normalized_breaker_status([
            {"code": "switch", "value": True},
            {"code": "cur_voltage", "value": 2398},
            {"code": "cur_power", "value": 55},
            {"code": "cur_current", "value": 42},
        ], [], True)
        self.assertEqual(row["relay_reported"], "ON")
        self.assertIsNone(row["voltage_v"])
        self.assertIsNone(row["current_a"])
        self.assertIsNone(row["power_w"])

    def test_rejects_repeated_pages(self):
        class Fake:
            def get_token(self):
                return "token"
            def _get(self, path, token):
                return [raw_inventory(i) for i in range(20)]
        with self.assertRaisesRegex(TuyaCloudError, "Repeated device"):
            discover_project_devices(Fake())

    def test_rejects_malformed_response(self):
        class Fake:
            def get_token(self):
                return "token"
            def _get(self, path, token):
                return {"devices": []}
        with self.assertRaisesRegex(TuyaCloudError, "page format"):
            discover_project_devices(Fake())

    def test_sanitized_names_and_secret_fields(self):
        row = raw_inventory(0)
        row["name"] = "Bad\n\x1b[31mName"
        row["customName"] = ""
        clean = normalize_device_record(row)
        self.assertEqual(clean["name"], "Bad [31mName")
        self.assertNotIn("localKey", clean)
        self.assertNotIn("ip", clean)
        self.assertNotIn("uuid", clean)
        self.assertEqual(safe_label(None), "Unnamed")

    def test_rejects_invalid_id(self):
        row = raw_inventory(0)
        row["id"] = "../commands"
        with self.assertRaises(TuyaCloudError):
            normalize_device_record(row)

    def test_no_http_writes_in_fleet_source(self):
        from pathlib import Path
        text = (
            Path(__file__).resolve().parents[1]
            / "app/power_devices/tuya_fleet.py"
        ).read_text(encoding="utf-8")
        for marker in ('method="POST"', 'method="PUT"', 'method="DELETE"',
                       "/commands"):
            self.assertNotIn(marker, text)


if __name__ == "__main__":
    unittest.main()
