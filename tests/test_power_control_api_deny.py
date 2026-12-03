"""Deny-only power API contract without optional HTTP test dependencies."""
import asyncio
import json
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from starlette.datastructures import Headers
from api.power_devices import create_power_devices_router


class FakeRequest:
    def __init__(self, value, headers=None, raw=None):
        self.payload = json.dumps(value, ensure_ascii=False).encode("utf-8") if raw is None else raw
        self.headers = Headers(headers={
            "content-type": "application/json",
            **(headers or {}),
        })

    async def body(self):
        return self.payload


class DeniedPowerApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        router = create_power_devices_router()
        cls.endpoint = staticmethod(next(
            route.endpoint for route in router.routes
            if route.path == "/api/power/control/preview"
        ))

    def send(self, payload, headers=None, raw=None):
        return asyncio.run(self.endpoint(FakeRequest(payload, headers, raw)))

    @staticmethod
    def valid(label="1.1", action="OFF"):
        return {
            "device": label,
            "action": action,
            "confirmation": (
                ("ОТКЛЮЧИТЬ" if action == "OFF" else "ВКЛЮЧИТЬ")
                + " ПИТАНИЕ " + label
            ),
        }

    def assert_rejected(self, payload, status, headers=None, raw=None):
        with self.assertRaises(HTTPException) as ctx:
            self.send(payload, headers, raw)
        self.assertEqual(ctx.exception.status_code, status)

    def test_feature_gate_precedes_processing(self):
        with patch("api.power_devices.app_config.POWER_DEVICES_ENABLED", False):
            self.assert_rejected(self.valid(), 404)

    def test_always_denies_even_with_spoofed_administrator(self):
        with patch("api.power_devices.app_config.POWER_DEVICES_ENABLED", True):
            for headers in ({}, {"x-remote-user": "asicadmin"},
                            {"x-remote-user": "root"}):
                with self.subTest(headers=headers):
                    response = self.send(self.valid(), headers)
                    self.assertEqual(response.status_code, 423)
                    result = json.loads(response.body)
                    self.assertEqual(result["decision"], "BLOCKED")
                    self.assertFalse(result["electrical_command_sent"])
                    self.assertFalse(result["control_enabled"])
                    self.assertFalse(result["audit_persisted"])
                    self.assertEqual(result["reason_codes"], ["POWER_DISPATCH_DISABLED"])

    def test_individual_circuit_validates_but_never_switches(self):
        with patch("api.power_devices.app_config.POWER_DEVICES_ENABLED", True):
            for label in ("1.1", "1.14", "1.30"):
                for action in ("ON", "OFF"):
                    with self.subTest(label=label, action=action):
                        self.assertEqual(self.send(self.valid(label, action)).status_code, 423)
            for label in ("1.0", "1.31", "1.01", "1.1/commands", "1.1,1.2"):
                with self.subTest(label=label):
                    self.assert_rejected(self.valid(label), 400)

    def test_rejects_missing_or_incorrect_confirmation(self):
        with patch("api.power_devices.app_config.POWER_DEVICES_ENABLED", True):
            for value in ("", "ВКЛЮЧИТЬ ПИТАНИЕ 1.1", None, True):
                payload = self.valid()
                payload["confirmation"] = value
                with self.subTest(value=value):
                    self.assert_rejected(payload, 400)

    def test_rejects_extra_command_fields(self):
        with patch("api.power_devices.app_config.POWER_DEVICES_ENABLED", True):
            payload = self.valid()
            payload["device_id"] = "untrusted"
            self.assert_rejected(payload, 400)
            self.assert_rejected(
                self.valid(), 415, headers={"content-type": "text/plain"}
            )

    def test_oversize_payload_is_denied(self):
        with patch("api.power_devices.app_config.POWER_DEVICES_ENABLED", True):
            payload = self.valid()
            payload["confirmation"] = "a" * 3000
            self.assert_rejected(payload, 413)


if __name__ == "__main__":
    unittest.main()
