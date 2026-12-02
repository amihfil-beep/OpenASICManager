"""Tests real HTTPS wire adapter without making real network requests."""
import json
from pathlib import Path
import unittest

from power_devices.command_transport import (
    PowerTransportError,
    prepare_single_switch_post,
)
from power_devices.https_transport import TuyaSingleCommandHTTPS


def prepared():
    return prepare_single_switch_post(
        access_id="test_client", access_secret="test_secret",
        access_token="test_token", device_id="abcdef123456",
        desired_on=False, timestamp_ms="1796210010000",
        nonce="abcdef1234567890",
    )


class FakeResponse:
    def __init__(self, content):
        self.content = content
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self, size):
        return self.content[:size]


class TuyaSingleCommandHTTPSTests(unittest.TestCase):
    def test_disabled_by_default(self):
        with self.assertRaises(PowerTransportError):
            TuyaSingleCommandHTTPS(region="central-europe")

    def test_fully_validated_single_post_without_real_network(self):
        calls = []
        def fake_open(req, timeout):
            calls.append((req, timeout))
            return FakeResponse(b'{"success":true,"result":true}')
        adapter = TuyaSingleCommandHTTPS(
            region="central-europe",
            enable_transport=True,
            opener=fake_open,
        )
        self.assertEqual(adapter.send_once(prepared()), "ACKNOWLEDGED_NOT_VERIFIED")
        self.assertEqual(len(calls), 1)
        req, timeout = calls[0]
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(timeout, 8)
        self.assertEqual(
            req.full_url,
            "https://openapi.tuyaeu.com/v1.0/iot-03/devices/abcdef123456/commands",
        )
        self.assertEqual(json.loads(req.data), {
            "commands": [{"code": "switch", "value": False}]
        })

    def test_timeout_unknown_never_auto_retry(self):
        calls = []
        def fail(req, timeout):
            calls.append(1)
            raise TimeoutError("do not expose private details")
        adapter = TuyaSingleCommandHTTPS(
            region="central-europe", enable_transport=True, opener=fail,
        )
        with self.assertRaisesRegex(PowerTransportError, "unknown"):
            adapter.send_once(prepared())
        self.assertEqual(calls, [1])

    def test_invalid_payload_and_unknown_region_prevent_network(self):
        called = []
        def fake(req, timeout):
            called.append(1)
            return FakeResponse(b'{"success":true,"result":true}')
        with self.assertRaises(PowerTransportError):
            TuyaSingleCommandHTTPS(
                region="invalid", enable_transport=True, opener=fake,
            )
        adapter = TuyaSingleCommandHTTPS(
            region="central-europe", enable_transport=True, opener=fake,
        )
        item = prepared()
        item["body"] = b'{"commands":[{"code":"switch","value":false},{"code":"switch","value":true}]}'
        with self.assertRaises(PowerTransportError):
            adapter.send_once(item)
        self.assertEqual(called, [])

    def test_error_response_is_not_claimed_as_success(self):
        for response, expected in (
            (b'{"success":false,"result":false}', "REJECTED"),
            (b'{"success":true}', "UNKNOWN"),
        ):
            with self.subTest(response=response):
                adapter = TuyaSingleCommandHTTPS(
                    region="central-europe",
                    enable_transport=True,
                    opener=lambda req, timeout: FakeResponse(response),
                )
                self.assertEqual(adapter.send_once(prepared()), expected)

    def test_oversize_response_denied(self):
        adapter = TuyaSingleCommandHTTPS(
            region="central-europe", enable_transport=True,
            opener=lambda req, timeout: FakeResponse(b"x" * 17000),
        )
        with self.assertRaises(PowerTransportError):
            adapter.send_once(prepared())

    def test_no_production_runtime_imports_sender(self):
        root = Path(__file__).resolve().parents[1]
        for relative in (
            "app/app.py", "app/api/power_devices.py",
            "app/power_devices/offline_executor_simulator.py",
        ):
            with self.subTest(relative=relative):
                source = (root / relative).read_text(encoding="utf-8")
                self.assertNotIn("https_transport", source)


if __name__ == "__main__":
    unittest.main()
