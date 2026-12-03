"""Tests for fail-closed Unix Power Worker. No real worker is started."""
import json
import os
from pathlib import Path
import socket
import unittest

from power_devices.worker_unix_deny import deny_request


class UnixPowerWorkerTests(unittest.TestCase):
    def exchange(self, message, expected_uid=None):
        client, server = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            if message:
                client.sendall(message)
            return json.loads(deny_request(
                server,
                expected_uid=os.getuid() if expected_uid is None else expected_uid,
            ))
        finally:
            client.close()
            server.close()

    def test_allowed_peer_still_denied(self):
        response = self.exchange(
            '{"device":"1.1","action":"OFF","confirmation":"ОТКЛЮЧИТЬ ПИТАНИЕ 1.1"}\n'.encode("utf-8")
        )
        self.assertEqual(response["decision"], "BLOCKED")
        self.assertEqual(
            response["reason_codes"],
            ["HUMAN_ADMIN_AUTHORIZATION_NOT_VERIFIED", "POWER_DISPATCH_DISABLED"],
        )
        self.assertFalse(response["electrical_command_sent"])
        self.assertFalse(response["control_enabled"])

    def test_unknown_peer_uid_denied_before_parsing(self):
        response = self.exchange(
            '{"device":"1.1","action":"OFF","confirmation":"ОТКЛЮЧИТЬ ПИТАНИЕ 1.1"}\n'.encode("utf-8"),
            expected_uid=2147483647,
        )
        self.assertEqual(response["reason_codes"][0], "UNAUTHORIZED_PEER")

    def test_malformed_and_oversized_ipc_denied(self):
        for message in (
            b"not-json\n",
            b'{"device":"1.1"}\n',
            b'{"device":"1.1","action":"OFF","confirmation":"x","enable":true}\n',
            b'{"device":"1.1","action":"OFF","confirmation":"x"}',
            b"x" * 2049,
        ):
            with self.subTest(message=message[:40]):
                response = self.exchange(message)
                self.assertEqual(response["reason_codes"][0], "INVALID_IPC_MESSAGE")
                self.assertFalse(response["electrical_command_sent"])

    def test_no_web_or_tuya_command_integration(self):
        root = Path(__file__).resolve().parents[1]
        api = (root / "app/api/power_devices.py").read_text(encoding="utf-8")
        app = (root / "app/app.py").read_text(encoding="utf-8")
        worker = (
            root / "app/power_devices/worker_unix_deny.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn("worker_unix_deny", api + app)
        for marker in (
            "https_transport", "command_transport", "control_protocol",
            "access_secret", "access_token", "urllib", "subprocess",
        ):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, worker)

    def test_systemd_unit_has_no_automatic_install_and_no_network(self):
        root = Path(__file__).resolve().parents[1]
        unit = (
            root / "deploy/systemd/openasicmanager-power-deny.service"
        ).read_text(encoding="utf-8")
        for marker in (
            "User=openasicmanager-power",
            "Group=openasicmanager",
            "RuntimeDirectory=openasicmanager-power",
            "PrivateNetwork=true",
            "RestrictAddressFamilies=AF_UNIX",
            "IPAddressDeny=any",
            "NoNewPrivileges=true",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, unit)
        self.assertNotIn("[Install]", unit)


if __name__ == "__main__":
    unittest.main()
