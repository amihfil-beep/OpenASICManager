"""One-time operator second factor and default-deny power API acceptance."""
import asyncio
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from starlette.datastructures import Headers
from api.power_devices import create_power_devices_router
from power_devices.worker_totp import verify_and_consume_otp


SECRET = b"power-worker-testing-secret-not-for-production-2026"
ACTOR = "asicadmin"
NOW = 1796210010


def otp(secret, now):
    digest = hmac.new(
        secret, struct.pack(">Q", now // 30), hashlib.sha1,
    ).digest()
    shift = digest[-1] & 15
    value = struct.unpack(">I", digest[shift:shift + 4])[0] & 0x7fffffff
    return str(value % 1000000).zfill(6)


class BrowserRequest:
    def __init__(self, value, *, user=ACTOR, origin="https://asc.alvaruscapital.com"):
        self.headers = Headers({
            "content-type": "application/json",
            "host": "asc.alvaruscapital.com",
            "origin": origin,
            "x-remote-user": user,
        })
        self.client = type("Peer", (), {"host": "127.0.0.1"})()
        self.value = value

    async def body(self):
        return json.dumps(self.value, ensure_ascii=False).encode("utf-8")


class PowerOperatorAcceptance(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = directory.name
        self.credentials = os.path.join(self.directory, "operators.json")
        self.replay = os.path.join(self.directory, "operator-otp.sqlite3")
        Path(self.credentials).write_text(
            json.dumps({"operators": {
                ACTOR: base64.b32encode(SECRET).decode("ascii"),
            }}), encoding="utf-8",
        )
        os.chmod(self.credentials, 0o600)

    def verify(self, code, now=NOW):
        return verify_and_consume_otp(
            operator=ACTOR, otp=code, now=now,
            credential_path=self.credentials, replay_path=self.replay,
        )

    def test_valid_code_is_consumed_once(self):
        value = otp(SECRET, NOW)
        self.assertTrue(self.verify(value))
        self.assertFalse(self.verify(value))

    def test_unpadded_standard_base32_secret_is_supported(self):
        Path(self.credentials).write_text(
            json.dumps({"operators": {
                ACTOR: base64.b32encode(SECRET).decode("ascii").rstrip("="),
            }}), encoding="utf-8",
        )
        self.assertTrue(self.verify(otp(SECRET, NOW)))

    def test_enrollment_script_has_no_service_activation(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "scripts/power-worker-enroll-asicadmin.py"
        ).read_text(encoding="utf-8")
        self.assertIn("secrets.token_bytes(32)", source)
        self.assertNotIn("systemctl", source)
        self.assertNotIn("TuyaSingleCommandHTTPS", source)

    def test_invalid_operator_and_code_denied(self):
        self.assertFalse(self.verify("00000x"))
        self.assertFalse(verify_and_consume_otp(
            operator="nobody", otp=otp(SECRET, NOW), now=NOW,
            credential_path=self.credentials, replay_path=self.replay,
        ))

    def test_failed_guesses_are_rate_limited(self):
        for i in range(5):
            self.assertFalse(self.verify("000000" if otp(SECRET, NOW) != "000000" else "999999"))
        self.assertFalse(self.verify(otp(SECRET, NOW)))
        # A new valid code is accepted only after the cooldown has expired.
        later = NOW + 301
        self.assertTrue(self.verify(otp(SECRET, later), now=later))

    def test_old_code_denied(self):
        self.assertFalse(self.verify(otp(SECRET, NOW - 180)))

    def test_unsafe_credential_file_denied(self):
        from power_devices.worker_totp import OperatorAuthError
        os.chmod(self.credentials, 0o644)
        with self.assertRaises(OperatorAuthError):
            self.verify(otp(SECRET, NOW))

    def test_worker_verification_api_never_allows_switching(self):
        router = create_power_devices_router()
        endpoint = next(
            route.endpoint for route in router.routes
            if route.path == "/api/power/control/verify-operator"
        )
        item = {
            "device": "1.1", "action": "OFF",
            "confirmation": "ОТКЛЮЧИТЬ ПИТАНИЕ 1.1",
            "otp": otp(SECRET, NOW),
        }
        with patch("api.power_devices.app_config.POWER_DEVICES_ENABLED", True), \
             patch("api.power_devices.app_config.PUBLIC_DOMAIN",
                   "asc.alvaruscapital.com"), \
             patch("api.power_devices.app_config.POWER_WORKER_TOTP_PREVIEW_ENABLED",
                   True), \
             patch("api.power_devices.power_worker_operator_probe",
                   return_value="SECOND_FACTOR_VERIFIED_POWER_BLOCKED") as probe:
            response = asyncio.run(endpoint(BrowserRequest(item)))
        value = json.loads(response.body)
        self.assertEqual(response.status_code, 423)
        self.assertEqual(value["decision"], "BLOCKED")
        self.assertFalse(value["electrical_command_sent"])
        self.assertFalse(value["control_enabled"])
        self.assertEqual(
            value["verification_status"],
            "SECOND_FACTOR_VERIFIED_POWER_BLOCKED",
        )
        probe.assert_called_once()

    def test_cross_origin_and_claimed_user_do_not_reach_worker(self):
        router = create_power_devices_router()
        endpoint = next(
            route.endpoint for route in router.routes
            if route.path == "/api/power/control/verify-operator"
        )
        item = {
            "device": "1.1", "action": "OFF",
            "confirmation": "ОТКЛЮЧИТЬ ПИТАНИЕ 1.1",
            "otp": otp(SECRET, NOW),
        }
        for options in (
            {"origin": "https://evil.example"},
            {"user": "root"},
        ):
            with self.subTest(options=options), \
                 patch("api.power_devices.app_config.POWER_DEVICES_ENABLED", True), \
                 patch("api.power_devices.app_config.PUBLIC_DOMAIN",
                       "asc.alvaruscapital.com"), \
                 patch("api.power_devices.app_config.POWER_WORKER_TOTP_PREVIEW_ENABLED",
                       True), \
                 patch("api.power_devices.power_worker_operator_probe") as probe:
                response = asyncio.run(endpoint(BrowserRequest(item, **options)))
                self.assertEqual(response.status_code, 423)
                probe.assert_not_called()


if __name__ == "__main__":
    unittest.main()
