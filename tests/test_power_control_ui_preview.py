"""Regression gates for the existing Power Devices dashboard controls."""
from pathlib import Path
import unittest


HTML = Path(__file__).resolve().parents[1] / "app/ui/power_devices.html"
API = Path(__file__).resolve().parents[1] / "app/api/power_devices.py"


class PowerControlDashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = HTML.read_text(encoding="utf-8")
        cls.api = API.read_text(encoding="utf-8")

    def test_existing_dashboard_and_metrics_are_preserved(self):
        for marker in ('id="devices"', 'id="filter"', 'id="refresh"',
                       "device.voltage_v", "device.current_a",
                       "device.power_w", '"/api/power/devices"'):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.page)

    def test_on_off_controls_use_existing_cards(self):
        self.assertIn('for (const action of ["ON", "OFF"])', self.page)
        self.assertIn('card.appendChild(actions)', self.page)
        self.assertIn('device.name === "1.1"', self.page)
        self.assertIn('btn.disabled = !eligible || device.relay_reported === action', self.page)
        self.assertIn('cacheInfo.cache_status === "fresh"', self.page)
        self.assertIn("device.cloud_online === true", self.page)

    def test_confirmation_is_non_dispatching_local_preview(self):
        for marker in ('id="power-confirm"', 'id="power-ack"',
                       'id="power-preview"', "ui.dialog.showModal()",
                       "ui.acknowledge.checked", "Команда НЕ отправлена"):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.page)
        self.assertNotIn('fetch("/api/power/commands', self.page)
        self.assertNotIn('fetch("/api/power/switch', self.page)
        self.assertIn('fetch("/api/power/control/preview"', self.page)
        self.assertIn('method: "POST"', self.page)
        self.assertIn('@router.post("/api/power/control/preview")', self.api)
        self.assertIn('"POWER_DISPATCH_DISABLED"', self.api)

    def test_no_bulk_power_operations(self):
        self.assertNotIn("Promise.all(", self.page)
        self.assertNotIn("bulk_power", self.page)


if __name__ == "__main__":
    unittest.main()
