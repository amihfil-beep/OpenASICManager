"""Power control readiness: strict GET-only, one circuit, no switching."""
import unittest
from urllib.parse import parse_qs, urlsplit

from power_devices.control_readiness import evaluate_one_breaker
from power_devices.tuya_cloud import (
    ReadOnlyTuyaCloud,
    TuyaCloudError,
    normalized_control_functions,
)


class OneBreakerControlReadinessTests(unittest.TestCase):
    def make_cloud(
        self, *, function_type="Boolean", status_code="switch",
        outside=False, device_online=True, include_function=True,
    ):
        requests = []
        devices = [
            {"id": "outside_door_001", "name": "Входная дверь алварус 23"},
            {"id": "outside_switch_002", "name": "BNS/SH-3/16A/WIFI"},
        ]
        for number in range(1, 31):
            if number == 15:
                continue
            devices.append({
                "id": f"safe_farm_device_{number:04d}abc",
                "name": f"1.{number}",
            })

        selected_id = next(x["id"] for x in devices if x["name"] == "1.1")
        def fake_json(url, headers):
            requests.append((url, dict(headers)))
            path = urlsplit(url).path
            if path == "/v1.0/token":
                self.assertNotIn("access_token", headers)
                return {
                    "success": True,
                    "result": {"access_token": "SECRET_TOKEN"},
                }
            self.assertEqual(headers["access_token"], "SECRET_TOKEN")
            if path == "/v2.0/cloud/thing/device":
                query = parse_qs(urlsplit(url).query)
                last_id = query.get("last_id", [None])[0]
                start = 0 if last_id is None else (
                    next(i for i, row in enumerate(devices) if row["id"] == last_id) + 1
                )
                return {
                    "success": True,
                    "result": [
                        {
                            "id": item["id"],
                            "name": item["name"],
                            "customName": item["name"],
                            "productId": "verified_breaker_product",
                            "category": "dlq",
                            "isOnline": (
                                device_online if item["id"] == selected_id else True
                            ),
                            "localKey": "SECRET_LOCAL_KEY",
                        }
                        for item in devices[start:start + 20]
                    ],
                }
            if path.endswith("/status"):
                self.assertEqual(
                    path, f"/v1.0/iot-03/devices/{selected_id}/status"
                )
                return {
                    "success": True,
                    "result": [
                        {"code": status_code, "value": True},
                        {"code": "cur_voltage", "value": 2398},
                        {"code": "private", "value": "SECRET_DATA"},
                    ],
                }
            if path.endswith("/functions"):
                self.assertEqual(
                    path, f"/v1.0/iot-03/devices/{selected_id}/functions"
                )
                return {
                    "success": True,
                    "result": {
                        "category": "dlq",
                        "functions": ([{
                            "code": "switch",
                            "name": "SECRET_FUNCTION_NAME",
                            "desc": "SECRET_DESCRIPTION",
                            "type": function_type,
                            "values": "{}",
                        }] if include_function else []),
                    },
                }
            self.fail("Unexpected path: " + path)
        cloud = ReadOnlyTuyaCloud(
            "central-europe", "clientID", "clientSecret",
            request_json=fake_json,
        )
        return cloud, requests

    def test_exact_farm_device_get_functions_and_status_only(self):
        cloud, requests = self.make_cloud()
        result = evaluate_one_breaker(cloud, "1.1")
        self.assertEqual(result["device"], "1.1")
        self.assertEqual(result["project_total"], 31)
        self.assertEqual(result["excluded_count"], 2)
        self.assertEqual(result["farm_found"], 29)
        self.assertEqual(result["missing_farm_names"], ["1.15"])
        self.assertEqual(result["relay_reported"], "ON")
        self.assertTrue(result["boolean_switch_command_declared"])
        self.assertFalse(result["physical_mapping_verified"])
        self.assertFalse(result["control_enabled"])
        self.assertFalse(result["electrical_command_sent"])
        self.assertEqual(len(requests), 5)
        self.assertEqual(
            [urlsplit(url).path.rsplit("/", 1)[-1] for url, _ in requests[-2:]],
            ["status", "functions"],
        )
        self.assertFalse(any(
            "/commands" in url or "/shadow/actions" in url
            for url, _ in requests
        ))
        self.assertFalse(any("outside_door_001" in url for url, _ in requests))
        self.assertFalse(any("outside_switch_002" in url for url, _ in requests))
        for hidden in (
            "SECRET_LOCAL_KEY", "SECRET_TOKEN", "SECRET_FUNCTION_NAME",
            "SECRET_DESCRIPTION", "clientSecret", "safe_farm_device_",
        ):
            self.assertNotIn(hidden, str(result))

    def test_non_boolean_function_blocks_control(self):
        cloud, _ = self.make_cloud(function_type="Integer")
        result = evaluate_one_breaker(cloud, "1.1")
        self.assertFalse(result["boolean_switch_command_declared"])

    def test_readonly_status_is_not_control_authority(self):
        cloud, _ = self.make_cloud(include_function=False)
        result = evaluate_one_breaker(cloud, "1.1")
        self.assertFalse(result["boolean_switch_command_declared"])
        self.assertEqual(result["relay_reported"], "ON")

    def test_differing_status_code_fails_closed(self):
        cloud, _ = self.make_cloud(status_code="switch_1")
        with self.assertRaisesRegex(TuyaCloudError, "Boolean switch"):
            evaluate_one_breaker(cloud, "1.1")

    def test_offline_device_fails_before_status_read(self):
        cloud, requests = self.make_cloud(device_online=False)
        with self.assertRaisesRegex(TuyaCloudError, "ONLINE"):
            evaluate_one_breaker(cloud, "1.1")
        self.assertEqual(len(requests), 3)

    def test_missing_1_15_fails_before_status_read(self):
        cloud, requests = self.make_cloud()
        with self.assertRaisesRegex(TuyaCloudError, "missing"):
            evaluate_one_breaker(cloud, "1.15")
        self.assertEqual(len(requests), 3)

    def test_foreign_and_invalid_device_labels_rejected_before_cloud_calls(self):
        for label in (
            "Входная дверь алварус 23", "BNS/SH-3/16A/WIFI",
            "1.0", "1.31", "1.01", "1.1/commands", "1.1 EXTRA",
        ):
            cloud, requests = self.make_cloud()
            with self.subTest(label=label), self.assertRaises(ValueError):
                evaluate_one_breaker(cloud, label)
            self.assertEqual(requests, [])

    def test_functions_reject_duplicates_and_untrusted_fields(self):
        with self.assertRaisesRegex(TuyaCloudError, "Duplicate"):
            normalized_control_functions({"functions": [
                {"code": "switch", "type": "Boolean"},
                {"code": "switch", "type": "Boolean"},
            ]})
        with self.assertRaisesRegex(TuyaCloudError, "structure"):
            normalized_control_functions({"functions": "switch"})
        result = normalized_control_functions({
            "functions": [{
                "code": "switch",
                "type": "Boolean",
                "name": "PRIVATE_NAME",
                "values": "PRIVATE_VALUES",
            }]
        })
        self.assertEqual(result, [{"code": "switch", "boolean": True}])
        self.assertNotIn("PRIVATE", str(result))

    def test_web_switch_endpoint_has_no_cloud_credentials_or_post_sender(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        api_source = (root / "app/api/power_devices.py").read_text(
            encoding="utf-8"
        )
        cli_source = (
            root / "scripts/tuya-power-control-probe"
        ).read_text(encoding="utf-8")
        self.assertEqual(api_source.count('@router.post('), 1)
        self.assertNotIn('@router.post("/api/power/control/verify-operator")', api_source)
        self.assertNotIn('@router.post("/api/power/control/preview")', api_source)
        self.assertIn('@router.post("/api/power/control/execute")', api_source)
        self.assertNotIn('/commands', api_source)
        self.assertNotIn("post(", cli_source)
        self.assertNotIn("send_command", cli_source)
        self.assertIn("get_device_functions", (
            root / "app/power_devices/control_readiness.py"
        ).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
