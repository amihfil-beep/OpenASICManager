"""Tuya isolated transport contract: only injected test I/O, no live control."""
import json
from pathlib import Path
import unittest

from power_devices.command_transport import (
    DisabledTuyaCommandTransport,
    InjectedTuyaCommandTransport,
    PowerTransportError,
    classify_command_ack,
    interpret_switch_readback,
    prepare_single_switch_post,
)


def prepared():
    return prepare_single_switch_post(
        access_id="test_client", access_secret="test_secret",
        access_token="test_token", device_id="abcdef123456",
        desired_on=False, timestamp_ms="1796210010000",
        nonce="abcdef1234567890",
    )


class IsolatedTuyaCommandTests(unittest.TestCase):
    def test_signed_single_boolean_command_has_exact_path_and_body(self):
        item = prepared()
        self.assertEqual(
            item["path"], "/v1.0/iot-03/devices/abcdef123456/commands",
        )
        self.assertEqual(
            json.loads(item["body"]),
            {"commands": [{"code": "switch", "value": False}]},
        )
        self.assertEqual(len(item["headers"]["sign"]), 64)

    def test_production_default_denies_everything(self):
        with self.assertRaises(PowerTransportError):
            DisabledTuyaCommandTransport().send_once(prepared())

    def test_test_transport_requires_explicit_opt_in(self):
        with self.assertRaises(PowerTransportError):
            InjectedTuyaCommandTransport(request_callable=lambda *a: {}, test_mode=False)

    def test_only_one_fake_post_attempt(self):
        calls = []
        def fake(path, headers, body):
            calls.append((path, headers, body))
            return b'{"success":true,"result":true}'
        runner = InjectedTuyaCommandTransport(request_callable=fake, test_mode=True)
        self.assertEqual(runner.send_once(prepared()), "ACKNOWLEDGED_NOT_VERIFIED")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], prepared()["path"])

    def test_fake_network_error_never_retries(self):
        calls = []
        def fail(*args):
            calls.append(1)
            raise TimeoutError("secret value must not escape")
        runner = InjectedTuyaCommandTransport(request_callable=fail, test_mode=True)
        with self.assertRaisesRegex(PowerTransportError, "unknown") as ctx:
            runner.send_once(prepared())
        self.assertEqual(len(calls), 1)

    def test_rejects_multiple_commands_even_in_test_transport(self):
        calls = []
        runner = InjectedTuyaCommandTransport(
            request_callable=lambda *args: calls.append(1),
            test_mode=True,
        )
        item = prepared()
        item["body"] = b'{"commands":[{"code":"switch","value":false},{"code":"switch","value":true}]}'
        with self.assertRaises(PowerTransportError):
            runner.send_once(item)
        self.assertEqual(calls, [])

    def test_ack_is_not_verified_switch(self):
        self.assertEqual(
            classify_command_ack({"success": True, "result": True}),
            "ACKNOWLEDGED_NOT_VERIFIED",
        )
        self.assertEqual(
            classify_command_ack({"success": False, "result": False}),
            "REJECTED",
        )
        self.assertEqual(classify_command_ack({"success": True}), "UNKNOWN")
        self.assertEqual(
            interpret_switch_readback([{"code": "switch", "value": False}], False),
            "REPORTED_TARGET",
        )
        self.assertEqual(
            interpret_switch_readback([{"code": "switch", "value": True}], False),
            "REPORTED_MISMATCH",
        )
        for rows in ([], [{"code": "switch", "value": 0}],
                     [{"code": "switch", "value": False}] * 2):
            with self.subTest(rows=rows):
                self.assertEqual(interpret_switch_readback(rows, False), "UNKNOWN")

    def test_oversized_or_invalid_reply_never_claims_success(self):
        with self.assertRaises(PowerTransportError):
            classify_command_ack(b"X" * 16385)
        with self.assertRaises(PowerTransportError):
            classify_command_ack(b"invalid")

    def test_transport_is_not_wired_to_http_routes_or_worker(self):
        root = Path(__file__).resolve().parents[1]
        api = (root / "app/api/power_devices.py").read_text(encoding="utf-8")
        app = (root / "app/app.py").read_text(encoding="utf-8")
        source = (root / "app/power_devices/command_transport.py").read_text(encoding="utf-8")
        self.assertNotIn("command_transport", api + app)
        self.assertNotIn("urllib", source)
        self.assertNotIn("requests.", source)
        self.assertNotIn("httpx.", source)


if __name__ == "__main__":
    unittest.main()
