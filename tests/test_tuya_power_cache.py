"""Power cache acceptance: strict secret isolation, zero values and stale states."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException

import config as app_config
from api.power_devices import create_power_devices_router
from power_devices.cache import (
    PowerCacheError,
    make_cache_document,
    read_cached_power,
    validate_cache_document,
)
from ui.power_devices import power_devices_html


def farm_snapshot():
    devices = [
        {
            "id": "PRIVATE_TUYA_DEVICE_ID_DO_NOT_COPY",
            "name": f"1.{n}",
            "product_group": "private-model",
            "category": "dlq",
            "cloud_online": True,
            "relay_reported": "ON",
            "voltage_v": 240.0,
            "current_a": 0.0 if n in (2, 4, 6, 8, 10) else 0.042,
            "power_w": 0.0 if n in (2, 4, 6, 8, 10) else 5.5,
            "status_read_ok": True,
            "control_available": False,
            "fault_raw": 0,
            "energy_kwh": None,
        }
        for n in range(1, 31) if n != 15
    ]
    return {
        "project_total": 31,
        "excluded_count": 2,
        "missing_farm_names": ["1.15"],
        "devices": devices,
        "credential_secret": "MUST_NOT_BE_SERIALIZED",
        "other_objects": ["Входная дверь алварус 23", "BNS/SH-3/16A/WIFI"],
    }


class CacheValidationTests(unittest.TestCase):
    def setUp(self):
        self.document = make_cache_document(farm_snapshot(), timestamp=1900000000)

    def test_exact_farm_snapshot_without_credentials_or_external_devices(self):
        self.assertEqual(len(self.document["devices"]), 29)
        self.assertEqual(self.document["project_total"], 31)
        self.assertEqual(self.document["excluded_count"], 2)
        self.assertEqual(self.document["missing_farm_names"], ["1.15"])
        self.assertEqual(self.document["devices"][1]["power_w"], 0.0)
        self.assertEqual(self.document["devices"][1]["current_a"], 0.0)
        raw = json.dumps(self.document, ensure_ascii=False)
        for marker in (
            "PRIVATE_TUYA_DEVICE_ID_DO_NOT_COPY",
            "MUST_NOT_BE_SERIALIZED",
            "Входная дверь алварус 23",
            "BNS/SH-3/16A/WIFI",
            "localKey",
            "access_token",
            "client_secret",
            "fault_raw",
            "energy_kwh",
            "product_group",
        ):
            self.assertNotIn(marker, raw)

    def test_fresh_cache_retains_zero_power_and_on_report(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tuya-power.json"
            path.write_text(json.dumps(self.document), encoding="utf-8")
            path.chmod(0o640)
            data = read_cached_power(path, now=1900000600, max_age=1200)
        self.assertEqual(data["cache_status"], "fresh")
        self.assertEqual(data["count"], 29)
        self.assertEqual(data["expected_count"], 30)
        self.assertEqual(data["missing_farm_names"], ["1.15"])
        self.assertEqual(data["devices"][1]["power_w"], 0.0)
        self.assertEqual(data["devices"][1]["current_a"], 0.0)
        self.assertEqual(data["devices"][1]["relay_reported"], "ON")
        self.assertFalse(data["control_available"])

    def test_stale_data_become_unknown_not_off(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tuya-power.json"
            path.write_text(json.dumps(self.document), encoding="utf-8")
            path.chmod(0o640)
            data = read_cached_power(path, now=1900002400, max_age=1200)
        self.assertEqual(data["cache_status"], "stale")
        self.assertEqual(data["count"], 29)
        self.assertEqual(data["missing_farm_names"], ["1.15"])
        self.assertTrue(all(x["relay_reported"] == "UNKNOWN" for x in data["devices"]))
        self.assertTrue(all(x["cloud_online"] is None for x in data["devices"]))
        self.assertTrue(all(x["voltage_v"] is None for x in data["devices"]))
        self.assertTrue(all(x["power_w"] is None for x in data["devices"]))
        self.assertTrue(all(x["current_a"] is None for x in data["devices"]))
        self.assertTrue(all(x["control_available"] is False for x in data["devices"]))

    def test_two_hour_trial_refresh_with_three_hour_freshness(self):
        # 29 device status calls plus 1 token, 2 inventory pages,
        # and a model specification request ~= 33 calls per scan.
        # 12 scans/day * 31 days = 372 scans < 30000 / 33.
        estimated_monthly_calls = 33 * 12 * 31
        self.assertEqual(estimated_monthly_calls, 12276)
        self.assertLess(estimated_monthly_calls, 26000)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tuya-power.json"
            path.write_text(json.dumps(self.document), encoding="utf-8")
            path.chmod(0o640)
            # At 2 hours and some scheduling jitter, telemetry is fresh.
            fresh = read_cached_power(
                path, now=1900000000 + 2 * 3600 + 120,
                max_age=10800,
            )
            # One full missed collector cycle is NOT silently shown as current.
            expired = read_cached_power(
                path, now=1900000000 + 3 * 3600 + 1,
                max_age=10800,
            )
        self.assertEqual(fresh["cache_status"], "fresh")
        self.assertEqual(fresh["devices"][1]["power_w"], 0.0)
        self.assertEqual(fresh["devices"][1]["relay_reported"], "ON")
        self.assertEqual(expired["cache_status"], "stale")
        self.assertTrue(all(
            item["relay_reported"] == "UNKNOWN"
            and item["power_w"] is None
            for item in expired["devices"]
        ))

    def test_trial_timer_schedules_every_two_hours(self):
        timer = (
            Path(__file__).resolve().parents[1]
            / "deploy/systemd/openasicmanager-tuya-cache.timer"
        ).read_text(encoding="utf-8")
        self.assertIn("OnCalendar=*-*-* 00/2:00:00", timer)
        self.assertNotIn("OnCalendar=*:0/15", timer)
        self.assertIn("Persistent=true", timer)

    def test_missing_cache_is_unavailable_not_zero_farm(self):
        with tempfile.TemporaryDirectory() as directory:
            data = read_cached_power(
                Path(directory) / "does-not-exist.json",
                now=1900000100,
            )
        self.assertEqual(data["cache_status"], "unavailable")
        self.assertIsNone(data["project_total"])
        self.assertEqual(data["devices"], [])
        self.assertEqual(data["missing_farm_names"], [])
        self.assertEqual(data["expected_count"], 30)

    def test_future_timestamp_fails_to_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cache.json"
            path.write_text(json.dumps(self.document), encoding="utf-8")
            path.chmod(0o640)
            result = read_cached_power(
                path, now=1899999000, max_age=1200,
            )
        self.assertEqual(result["cache_status"], "stale")
        self.assertTrue(all(
            item["relay_reported"] == "UNKNOWN"
            for item in result["devices"]
        ))

    def test_reject_unsafe_fields_even_if_snapshot_is_otherwise_valid(self):
        for extra in ("client_secret", "localKey", "device_id", "token", "command"):
            with self.subTest(extra=extra):
                modified = json.loads(json.dumps(self.document))
                modified["devices"][0][extra] = "NEVER_EXPOSE_SECRET"
                with self.assertRaises(PowerCacheError):
                    validate_cache_document(modified)
        document = json.loads(json.dumps(self.document))
        document["access_token"] = "LEAK"
        with self.assertRaises(PowerCacheError):
            validate_cache_document(document)

    def test_reject_invalid_unsafe_values_and_missing_mismatch(self):
        bad = [
            {"schema": True},
            {"missing_farm_names": []},
            {"excluded_count": 1},
            {"project_total": 999},
        ]
        for changes in bad:
            document = dict(self.document)
            document.update(changes)
            with self.assertRaises(PowerCacheError):
                validate_cache_document(document)
        for field, value in (
            ("relay_reported", {"ON": True}),
            ("power_w", -2),
            ("voltage_v", 999999),
            ("current_a", float("nan")),
            ("control_available", True),
        ):
            document = json.loads(json.dumps(self.document))
            document["devices"][0][field] = value
            with self.subTest(field=field), self.assertRaises(PowerCacheError):
                validate_cache_document(document)
        duplicate = json.loads(json.dumps(self.document))
        duplicate["devices"][1]["name"] = "1.1"
        with self.assertRaises(PowerCacheError):
            validate_cache_document(duplicate)

    def test_symlink_and_world_readable_cache_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "cache.json"
            target.write_text(json.dumps(self.document), encoding="utf-8")
            target.chmod(0o644)
            with self.assertRaises(PowerCacheError):
                read_cached_power(target, now=1900000600)
            target.chmod(0o640)
            link = Path(directory) / "link.json"
            link.symlink_to(target)
            with self.assertRaises(OSError):
                read_cached_power(link, now=1900000600)

    def test_malformed_and_oversized_cache_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "cache.json"
            for value in ("not json", "x" * 66000):
                target.write_text(value, encoding="utf-8")
                target.chmod(0o600)
                with self.assertRaises(PowerCacheError):
                    read_cached_power(target, now=1900000600)


class PowerCloudRoutesTests(unittest.TestCase):
    @staticmethod
    def endpoint(route):
        router = create_power_devices_router()
        return next(x.endpoint for x in router.routes if x.path == route)

    def test_cloud_cache_mode_opt_in_and_no_live_tuya_request(self):
        with patch.object(app_config, "POWER_DEVICES_ENABLED", True), \
             patch.object(app_config, "POWER_DEVICES_CACHE_ENABLED", True), \
             patch.object(app_config, "POWER_DEVICES_CACHE_PATH", "/tmp/test-snapshot.json"), \
             patch.object(app_config, "POWER_DEVICES_CACHE_MAX_AGE_SECONDS", 1200), \
             patch("api.power_devices.read_cached_power", return_value={"source": "tuya_cloud_cache", "devices": []}) as reader, \
             patch("api.power_devices.list_power_devices") as catalog:
            response = self.endpoint("/api/power/devices")()
        self.assertEqual(json.loads(response.body)["source"], "tuya_cloud_cache")
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        reader.assert_called_once_with("/tmp/test-snapshot.json", max_age=1200)
        catalog.assert_not_called()

    def test_cloud_cache_routes_stay_disabled_when_power_feature_disabled(self):
        with patch.object(app_config, "POWER_DEVICES_ENABLED", False), \
             patch.object(app_config, "POWER_DEVICES_CACHE_ENABLED", True):
            with self.assertRaises(HTTPException) as raised:
                self.endpoint("/api/power/devices")()
        self.assertEqual(raised.exception.status_code, 404)

    def test_invalid_cache_never_exposes_exceptions_to_user(self):
        with patch.object(app_config, "POWER_DEVICES_ENABLED", True), \
             patch.object(app_config, "POWER_DEVICES_CACHE_ENABLED", True), \
             patch("api.power_devices.read_cached_power", side_effect=ValueError("Secret text here")):
            with self.assertRaises(HTTPException) as raised:
                self.endpoint("/api/power/devices")()
        self.assertEqual(raised.exception.status_code, 503)
        self.assertNotIn("Secret", raised.exception.detail)

    def test_browser_is_read_only_and_uses_local_cached_snapshot(self):
        html = power_devices_html()
        self.assertIn("/api/power/devices", html)
        self.assertIn("cache_status", html)
        self.assertIn("missing_farm_names", html)
        self.assertIn("Number.isFinite", html)
        self.assertIn("Список автоматов недоступен", html)
        self.assertIn("В последнем сохранённом снимке", html)
        self.assertIn('value.toFixed(decimals)', html)
        self.assertNotIn("api.telegram.org", html)
        self.assertNotIn("openapi.tuyaeu.com", html)
        self.assertNotIn("/commands", html)
        self.assertNotIn("/api/power/switch", html)

    def test_root_only_collector_is_not_imported_by_web_api(self):
        source = (Path(__file__).resolve().parents[1]
                  / "app/api/power_devices.py").read_text(encoding="utf-8")
        self.assertNotIn("ReadOnlyTuyaCloud", source)
        self.assertNotIn("get_device_status", source)
        self.assertNotIn("get_token", source)
        self.assertNotIn("tuya-cloud-cache-update", source)


if __name__ == "__main__":
    unittest.main()
