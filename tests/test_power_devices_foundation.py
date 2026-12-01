"""Read-only Smart Life power-device inventory and page regression tests."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException

import config as app_config
from api.power_devices import create_power_devices_router
from power_devices.catalog import normalize_catalog
from power_devices.repository import list_power_devices
from ui.dashboard import dashboard_html
from ui.power_devices import power_devices_html


def device(**overrides):
    data = {
        "id": "breaker-01",
        "name": "Power panel A",
        "model": "Test breaker",
        "ip": "192.168.10.42",
        "transport": "tuya_lan",
        "asic_names": ["ASIC-081", "ASIC-082"],
    }
    data.update(overrides)
    return data


class PowerCatalogTests(unittest.TestCase):
    def test_valid_local_device_is_explicitly_unverified(self):
        result = normalize_catalog({"devices": [device()]})
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["ip"], "192.168.10.42")
        self.assertEqual(result[0]["status"], "UNVERIFIED")
        self.assertIsNone(result[0]["power_w"])
        self.assertIsNone(result[0]["voltage_v"])
        self.assertFalse(result[0]["control_available"])

    def test_cloud_device_may_have_no_ip(self):
        result = normalize_catalog({
            "devices": [device(ip=None, transport="tuya_cloud")]
        })
        self.assertIsNone(result[0]["ip"])
        self.assertEqual(result[0]["transport"], "tuya_cloud")

    def test_local_device_must_have_ip(self):
        with self.assertRaises(ValueError):
            normalize_catalog({"devices": [device(ip=None)]})

    def test_invalid_or_public_ips_rejected(self):
        for value in ("127.0.0.1", "8.8.8.8", "::1",
                      "192.168.1.1;exit", "192.168.1.1:6668"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_catalog({"devices": [device(ip=value)]})

    def test_secret_fields_are_never_accepted_or_returned(self):
        for key in ("local_key", "device_id", "client_secret",
                    "token", "password", "dps", "relay_on"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                normalize_catalog({"devices": [device(**{key: "secret"})]})

    def test_duplicate_ids_rejected(self):
        with self.assertRaises(ValueError):
            normalize_catalog({
                "devices": [device(), device(name="Second")]
            })

    def test_unsupported_transport_rejected(self):
        with self.assertRaises(ValueError):
            normalize_catalog({
                "devices": [device(transport="arbitrary_tcp")]
            })

    def test_text_validation(self):
        for name in ("", "X" * 121, "unsafe\nheader"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                normalize_catalog({"devices": [device(name=name)]})

    def test_empty_inventory(self):
        self.assertEqual(normalize_catalog({"devices": []}), [])

    def test_no_extra_top_level_fields(self):
        with self.assertRaises(ValueError):
            normalize_catalog({
                "devices": [],
                "controls_enabled": True,
            })


class PowerInventoryFileTests(unittest.TestCase):
    def test_missing_inventory_returns_empty_list(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(
                app_config,
                "POWER_DEVICES_CATALOG_PATH",
                str(Path(folder) / "missing.json"),
            ):
                self.assertEqual(list_power_devices(), [])

    def test_read_only_file_and_no_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "power-devices.json"
            payload = json.dumps({"devices": [device()]})
            path.write_text(payload, encoding="utf-8")
            with patch.object(
                app_config,
                "POWER_DEVICES_CATALOG_PATH",
                str(path),
            ):
                result = list_power_devices()
            self.assertEqual(result[0]["status"], "UNVERIFIED")
            self.assertEqual(path.read_text(encoding="utf-8"), payload)

    def test_rejects_symlink_config(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "real.json"
            link = Path(folder) / "linked.json"
            target.write_text('{"devices":[]}', encoding="utf-8")
            link.symlink_to(target)
            with patch.object(
                app_config,
                "POWER_DEVICES_CATALOG_PATH",
                str(link),
            ), self.assertRaises(ValueError):
                list_power_devices()

    def test_rejects_large_config(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "large.json"
            path.write_text("A" * 70000, encoding="utf-8")
            with patch.object(
                app_config,
                "POWER_DEVICES_CATALOG_PATH",
                str(path),
            ), self.assertRaises(ValueError):
                list_power_devices()


class PowerRoutesTests(unittest.TestCase):
    def endpoint(self, route):
        router = create_power_devices_router()
        return next(
            item.endpoint for item in router.routes
            if item.path == route and "GET" in item.methods
        )

    def test_feature_flag_off_returns_404(self):
        with patch.object(
            app_config, "POWER_DEVICES_ENABLED", False
        ):
            for path in ("/power", "/api/power/devices"):
                with self.subTest(path=path):
                    with self.assertRaises(HTTPException) as raised:
                        self.endpoint(path)()
                    self.assertEqual(raised.exception.status_code, 404)

    def test_page_and_api_enabled_without_any_switch_commands(self):
        with patch.object(
            app_config, "POWER_DEVICES_ENABLED", True
        ), patch(
            "api.power_devices.list_power_devices",
            return_value=normalize_catalog({"devices": [device()]}),
        ):
            api = self.endpoint("/api/power/devices")()
            page = self.endpoint("/power")()

        self.assertEqual(api["mode"], "read_only")
        self.assertFalse(api["control_available"])
        self.assertEqual(api["count"], 1)
        self.assertEqual(api["devices"][0]["status"], "UNVERIFIED")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.headers["cache-control"], "no-store")
        self.assertIn(b"/api/power/devices", page.body)
        self.assertNotIn(b"/api/power/switch", page.body)

    def test_config_error_does_not_expose_sensitive_path(self):
        with patch.object(
            app_config, "POWER_DEVICES_ENABLED", True
        ), patch(
            "api.power_devices.list_power_devices",
            side_effect=ValueError("SECRET /root/power-key"),
        ):
            with self.assertRaises(HTTPException) as raised:
                self.endpoint("/api/power/devices")()
        self.assertEqual(raised.exception.status_code, 503)
        self.assertNotIn("SECRET", raised.exception.detail)


class PowerNavigationTests(unittest.TestCase):
    def test_dashboard_has_no_power_navigation_by_default(self):
        with patch.object(
            app_config, "POWER_DEVICES_ENABLED", False
        ):
            self.assertNotIn("powerDevicesNav", dashboard_html())

    def test_dashboard_adds_power_navigation_when_enabled(self):
        with patch.object(
            app_config, "POWER_DEVICES_ENABLED", True
        ):
            page = dashboard_html()
        self.assertIn('href="/power"', page)
        self.assertEqual(page.count('id="powerDevicesNav"'), 1)

    def test_power_ui_distinguishes_unverified_from_off(self):
        page = power_devices_html()
        self.assertIn("Не проверено", page)
        self.assertIn("control_available", page)
        self.assertIn("textContent", page)
        self.assertNotIn("set_status", page)


if __name__ == "__main__":
    unittest.main()
