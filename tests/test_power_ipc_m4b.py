"""M4b IPC contract tests; no Tuya Cloud or physical devices."""
import json
import socket
import struct
import unittest
from unittest.mock import patch

from module_sdk.power_ipc import PowerIPCError, send_power_command


class FakeSocket:
    def __init__(self, response=None, uid=2026, fail_after_send=False):
        self.response = response
        self.uid = uid
        self.fail_after_send = fail_after_send
        self.sent = []
        self.timeout = None
        self.connected = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def settimeout(self, value):
        self.timeout = value

    def connect(self, path):
        self.connected = path

    def getsockopt(self, level, option, size):
        return struct.pack("3i", 123, self.uid, 123)

    def sendall(self, value):
        self.sent.append(value)

    def recv(self, size):
        if self.fail_after_send:
            raise TimeoutError("ambiguous response")
        result = self.response
        self.response = b""
        return result or b""


class PowerIPCTests(unittest.TestCase):
    def run_command(self, sock, **kw):
        return send_power_command(
            "1.1", "OFF", "asicadmin",
            expected_uid=2026, request_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
            socket_factory=lambda *_: sock, **kw
        )

    def test_exactly_one_authenticated_message(self):
        reply = {
            "version": 1,
            "request_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
            "decision": "REPORTED_TARGET",
        }
        sock = FakeSocket((json.dumps(reply) + "\n").encode())
        self.assertEqual(self.run_command(sock), reply)
        self.assertEqual(len(sock.sent), 1)
        sent = json.loads(sock.sent[0])
        self.assertEqual(sent["device"], "1.1")
        self.assertEqual(sent["action"], "OFF")

    def test_wrong_unix_uid_never_sends(self):
        sock = FakeSocket(uid=999)
        with self.assertRaises(PowerIPCError):
            self.run_command(sock)
        self.assertFalse(sock.sent)

    def test_ambiguous_timeout_is_not_retried(self):
        sock = FakeSocket(fail_after_send=True)
        with self.assertRaises(PowerIPCError):
            self.run_command(sock)
        self.assertEqual(len(sock.sent), 1)

    def test_wrong_correlation_rejected(self):
        reply = {"version": 1, "request_id": "other", "decision": "ALREADY_SET"}
        with self.assertRaises(PowerIPCError):
            self.run_command(FakeSocket((json.dumps(reply) + "\n").encode()))

    def test_incorrect_device_rejected_before_connection(self):
        with self.assertRaises(PowerIPCError):
            send_power_command("1x1", "OFF", "asicadmin", expected_uid=2026,
                               socket_factory=lambda *_: self.fail("socket opened"))

    def test_non_admin_rejected_before_connection(self):
        with self.assertRaises(PowerIPCError):
            send_power_command("1.1", "ON", "engineer", expected_uid=2026,
                               socket_factory=lambda *_: self.fail("socket opened"))

    def test_unframed_or_extra_response_rejected(self):
        for raw in [b"{}", b"{}\n{}\n", b"\n", b"x" * 4097]:
            with self.subTest(raw=raw[:12]):
                with self.assertRaises(PowerIPCError):
                    self.run_command(FakeSocket(raw))


if __name__ == "__main__":
    unittest.main()
