"""Offline-only Tuya control protocol signing; never request electricity."""
import ast
import hashlib
import hmac
from pathlib import Path
import unittest

from power_devices.control_protocol import (
    command_path,
    encode_boolean_switch_command,
    sign_boolean_switch_post,
)


DEVICE_ID = "bf87a4ff11223344abcd"
TIMESTAMP = "1796210000000"
NONCE = "0123456789abcdef0123456789abcdef"


class PureTuyaSwitchProtocolTests(unittest.TestCase):
    def test_exact_single_boolean_command_bytes(self):
        self.assertEqual(
            encode_boolean_switch_command(True),
            b'{"commands":[{"code":"switch","value":true}]}',
        )
        self.assertEqual(
            encode_boolean_switch_command(False),
            b'{"commands":[{"code":"switch","value":false}]}',
        )

    def test_never_accept_untyped_or_arbitrary_commands(self):
        for value in (0, 1, None, "true", "false", [], {}, ("OFF",)):
            with self.subTest(value=value), self.assertRaises(ValueError):
                encode_boolean_switch_command(value)

    def test_endpoint_only_selected_tuya_device_and_no_query(self):
        self.assertEqual(
            command_path(DEVICE_ID),
            f"/v1.0/iot-03/devices/{DEVICE_ID}/commands",
        )
        for injected in (
            "", "a", "1.1", "../../../devices/other/commands",
            "device?query=x", "device%2F1234", "device id",
            "https://evil.example/commands", "x" * 129,
        ):
            with self.subTest(device=injected), self.assertRaises(ValueError):
                command_path(injected)

    def test_hmac_post_hashes_exact_body_not_empty_get_body(self):
        access_id = "SyntheticIDForTests"
        secret = "SyntheticSecretForTests"
        token = "SyntheticAccessToken"
        body = b'{"commands":[{"code":"switch","value":false}]}'
        method = b"POST\n"
        canonical = (
            method
            + hashlib.sha256(body).hexdigest().encode("ascii")
            + b"\n\n"
            + command_path(DEVICE_ID).encode("ascii")
        )
        signature_payload = (
            access_id + token + TIMESTAMP + NONCE
        ).encode("ascii") + canonical
        expected = hmac.new(
            secret.encode("ascii"),
            signature_payload,
            hashlib.sha256,
        ).hexdigest().upper()
        actual = sign_boolean_switch_post(
            access_id, secret, token, DEVICE_ID, False, TIMESTAMP, NONCE,
        )
        self.assertEqual(actual, expected)
        self.assertEqual(len(actual), 64)
        self.assertNotIn(secret, actual)
        self.assertNotIn(token, actual)

    def test_value_changes_digest_without_changing_device(self):
        yes = sign_boolean_switch_post(
            "id", "secret", "token", DEVICE_ID, True, TIMESTAMP, NONCE,
        )
        no = sign_boolean_switch_post(
            "id", "secret", "token", DEVICE_ID, False, TIMESTAMP, NONCE,
        )
        self.assertNotEqual(yes, no)

    def test_missing_authorization_and_invalid_nonce_fail_closed(self):
        base = ("id", "secret", "token", DEVICE_ID, True, TIMESTAMP, NONCE)
        for index, value in (
            (0, ""), (1, ""), (2, ""), (4, "false"),
            (5, "invalid"), (5, "1796210000"),
            (6, "short"), (6, "bad nonce"),
        ):
            args = list(base)
            args[index] = value
            with self.subTest(index=index, value=value), self.assertRaises(ValueError):
                sign_boolean_switch_post(*args)

    def test_control_protocol_has_no_network_or_web_route(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "app/power_devices/control_protocol.py"
        )
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.append(node.module or "")
        forbidden = ("socket", "urllib", "requests", "httpx", "http.client")
        self.assertFalse(any(
            name == prefix or name.startswith(prefix + ".")
            for name in imports for prefix in forbidden
        ), "Pure protocol module must never import network libraries")
        self.assertNotIn("@router.", source)
        self.assertNotIn("urlopen(", source)
        self.assertNotIn("Request(", source)
        api = (
            Path(__file__).resolve().parents[1]
            / "app/api/power_devices.py"
        ).read_text(encoding="utf-8")
        self.assertEqual(api.count('@router.post('), 1)
        self.assertNotIn('@router.post("/api/power/control/verify-operator")', api)
        self.assertNotIn('@router.post("/api/power/control/preview")', api)
        self.assertIn('@router.post("/api/power/control/execute")', api)
        self.assertNotIn('/commands', api)
        self.assertNotIn("sign_boolean_switch_post", api)


if __name__ == "__main__":
    unittest.main()
