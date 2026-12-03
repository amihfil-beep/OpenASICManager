"""Regression gates for production Tuya power dashboard."""
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
HTML=ROOT/"app/ui/power_devices.html"
API=ROOT/"app/api/power_devices.py"

class PowerControlDashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page=HTML.read_text(encoding="utf-8")
        cls.api=API.read_text(encoding="utf-8")

    def test_inventory_and_metrics_preserved(self):
        for marker in ('id="devices"','id="filter"','id="refresh"',
                       "item.voltage_v","item.current_a","item.power_w",
                       '"/api/power/devices"'):
            with self.subTest(marker=marker):
                self.assertIn(marker,self.page)

    def test_on_off_for_each_online_circuit(self):
        self.assertIn('for(const action of ["ON","OFF"])',self.page)
        self.assertIn("item.control_available",self.page)
        self.assertIn("item.relay_reported===action",self.page)
        self.assertNotIn('device.name === "1.1"',self.page)
        self.assertNotIn("power-otp",self.page)

    def test_real_command_route_has_confirmation_and_same_origin(self):
        self.assertIn('"/api/power/control/execute"',self.page)
        self.assertIn("window.confirm(",self.page)
        self.assertIn('credentials:"same-origin"',self.page)
        self.assertIn('@router.post("/api/power/control/execute")',self.api)
        self.assertIn('request.headers.get("origin")',self.api)
        self.assertIn('request.headers.get("x-remote-user")',self.api)
        self.assertNotIn("openapi.tuyaeu.com",self.page)
        self.assertNotIn("client_secret",self.page)

    def test_no_bulk_power_operations(self):
        self.assertNotIn("Promise.all(",self.page)
        self.assertNotIn("bulk_power",self.page)

if __name__=="__main__":
    unittest.main()
