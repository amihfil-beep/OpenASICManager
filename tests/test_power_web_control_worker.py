"""Tuya live-control worker regression: fake cloud only, NO HTTP."""
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from power_devices.worker_tuya_control import (
    CIRCUIT, CircuitJournal, ControlFailure, execute_action, validate_request,
)


class FakeCloud:
    def __init__(self):
        self.on = True
        self.fail_readback = False
        self.calls = 0

    def get_token(self):
        return "fake-token"

    def get_device_functions(self, device_id, token=None):
        return [{"code": "switch", "boolean": True}]

    def get_device_status(self, device_id, token=None):
        self.calls += 1
        if self.fail_readback and self.calls > 1:
            raise OSError("fake network timeout")
        return [{"code": "switch", "value": self.on}]


class FakeSender:
    def __init__(self, cloud, *, status="ACKNOWLEDGED_NOT_VERIFIED", fail=False):
        self.cloud = cloud
        self.status = status
        self.fail = fail
        self.calls = 0

    def send_once(self, prepared):
        self.calls += 1
        if self.fail:
            raise TimeoutError("simulated network uncertainty")
        if self.status == "ACKNOWLEDGED_NOT_VERIFIED":
            self.cloud.on = False
        return self.status


class PowerWorkerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name) / "private"
        base.mkdir(mode=0o700)
        self.path = str(base / "operations.sqlite3")
        self.journal = CircuitJournal(self.path)
        self.addCleanup(self.journal.db.close)
        self.cloud = FakeCloud()
        self.sender = FakeSender(self.cloud)
        self.patch1 = patch(
            "power_devices.worker_tuya_control.discover_project_devices",
            return_value=[{
                "id": "abcdefgh1234", "name": "1.1",
                "cloud_online": True, "product_id": "test",
            }],
        )
        self.patch2 = patch(
            "power_devices.worker_tuya_control.select_farm_devices",
            side_effect=lambda inventory: (inventory, []),
        )
        self.patch1.start()
        self.patch2.start()
        self.addCleanup(self.patch1.stop)
        self.addCleanup(self.patch2.stop)

    def invoke(self, *, device="1.1", action="OFF", sender=None):
        return execute_action(
            {"device":device,"action":action,"actor":"asicadmin",
             "issued_at":int(time.time())},
            journal=self.journal, cloud=self.cloud,
            sender=self.sender if sender is None else sender,
            sleep=lambda _: None,
        )

    def test_exact_farm_labels(self):
        for number in range(1,31):
            self.assertIsNotNone(CIRCUIT.fullmatch(f"1.{number}"))
        for bad in ("1.0","1.31","2.1","1.01","1.a","1x1"):
            self.assertIsNone(CIRCUIT.fullmatch(bad))

    def test_auth_is_restricted_to_nginx_operator(self):
        with self.assertRaises(ControlFailure):
            validate_request({"device":"1.1","action":"OFF","actor":"engineer"})
        with self.assertRaises(ControlFailure):
            validate_request({"device":"1.1","action":"REBOOT","actor":"asicadmin"})

    def test_off_success_confirms_readback_and_clears_lock(self):
        result = self.invoke()
        self.assertEqual(result["decision"],"REPORTED_TARGET")
        self.assertEqual(result["relay_reported"],"OFF")
        self.assertEqual(self.sender.calls,1)
        self.assertEqual(self.journal.state("1.1"),"CLEAN")

    def test_noop_does_not_send(self):
        result=self.invoke(action="ON")
        self.assertEqual(result["decision"],"ALREADY_SET")
        self.assertEqual(self.sender.calls,0)

    def test_unknown_timeout_stays_locked_after_restart(self):
        sender=FakeSender(self.cloud,fail=True)
        with self.assertRaises(ControlFailure):
            self.invoke(sender=sender)
        self.assertEqual(sender.calls,1)
        self.assertEqual(self.journal.state("1.1"),"UNKNOWN")
        self.assertEqual(CircuitJournal(self.path).state("1.1"),"UNKNOWN")
        with self.assertRaises(ControlFailure):
            self.invoke()
        self.assertEqual(self.sender.calls,0)

    def test_rejected_post_stays_locked(self):
        sender=FakeSender(self.cloud,status="REJECTED")
        result=self.invoke(sender=sender)
        self.assertEqual(result["decision"],"UNKNOWN")
        self.assertEqual(self.journal.state("1.1"),"UNKNOWN")

    def test_readback_failure_stays_locked(self):
        self.cloud.fail_readback=True
        result=self.invoke()
        self.assertEqual(result["decision"],"UNKNOWN")
        self.assertEqual(self.journal.state("1.1"),"UNKNOWN")

    def test_manual_reconciliation_is_explicit(self):
        sender=FakeSender(self.cloud,fail=True)
        with self.assertRaises(ControlFailure):
            self.invoke(sender=sender)
        self.journal.release_after_manual_check("1.1")
        self.assertEqual(self.journal.state("1.1"),"CLEAN")
        with self.assertRaises(ControlFailure):
            self.journal.release_after_manual_check("1.1")

    def test_journal_crash_before_result_keeps_lock(self):
        self.journal.begin("1.1","OFF","a"*32)
        new=CircuitJournal(self.path)
        self.addCleanup(new.db.close)
        self.assertEqual(new.state("1.1"),"SEND_STARTED")
        with self.assertRaises(ControlFailure):
            self.invoke()

    def test_unavailable_farm_does_not_send(self):
        with patch("power_devices.worker_tuya_control.select_farm_devices",
                   return_value=([],[])):
            with self.assertRaises(ControlFailure):
                self.invoke()
        self.assertEqual(self.sender.calls,0)


if __name__=="__main__":
    unittest.main()
