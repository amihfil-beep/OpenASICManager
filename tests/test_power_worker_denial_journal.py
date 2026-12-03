"""Worker refusal journal: durable persistence, access control and failure."""
import json
import os
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from power_devices.worker_denial_journal import (
    WorkerJournalError, append_denial_event,
)
from power_devices.worker_unix_deny import deny_request


PROPOSAL = (
    '{"device":"1.1","action":"OFF",'
    '"confirmation":"ОТКЛЮЧИТЬ ПИТАНИЕ 1.1"}\n'
).encode("utf-8")


class WorkerDenialJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = os.path.join(self.temp.name, "denials.jsonl")

    def record(self, **kw):
        return append_denial_event(path=self.path, **kw)

    def test_denial_persisted_before_response(self):
        client, server = socket.socketpair()
        try:
            client.sendall(PROPOSAL)
            result = deny_request(
                server, expected_uid=os.getuid(), journal=self.record
            )
        finally:
            client.close()
            server.close()
        self.assertIn(b'"decision":"BLOCKED"', result)
        rows = Path(self.path).read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(rows), 1)
        event = json.loads(rows[0])
        self.assertEqual(event["event"], "POWER_IPC_DENIED")
        self.assertEqual(event["reason"], "HUMAN_ADMIN_AUTHORIZATION_NOT_VERIFIED")
        self.assertEqual(event["circuit"], "1.1")
        self.assertEqual(event["action"], "OFF")
        self.assertFalse(event["electrical_command_sent"])
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_verified_operator_is_audited_without_storing_code(self):
        message = json.dumps({
            "operation": "VERIFY_OPERATOR",
            "device": "1.1",
            "action": "OFF",
            "confirmation": "ОТКЛЮЧИТЬ ПИТАНИЕ 1.1",
            "operator": "asicadmin",
            "otp": "123456",
        }, ensure_ascii=False).encode("utf-8") + b"\n"
        client, server = socket.socketpair()
        try:
            client.sendall(message)
            with patch(
                "power_devices.worker_unix_deny.verify_and_consume_otp",
                return_value=True,
            ), patch(
                "power_devices.worker_unix_deny.load_circuit_manifest",
                return_value={"1.1": object()},
            ):
                answer = deny_request(
                    server, expected_uid=os.getuid(), journal=self.record,
                )
        finally:
            client.close()
            server.close()
        self.assertIn(b'"decision":"BLOCKED"', answer)
        contents = Path(self.path).read_text(encoding="utf-8")
        self.assertNotIn("123456", contents)
        event = json.loads(contents.strip())
        self.assertEqual(event["verified_operator"], "asicadmin")
        self.assertEqual(event["reason"], "PHYSICAL_LINE_NOT_VERIFIED")
        self.assertFalse(event["electrical_command_sent"])

    def test_missing_physical_mapping_still_denies_after_otp(self):
        message = json.dumps({
            "operation": "VERIFY_OPERATOR",
            "device": "1.1", "action": "OFF",
            "confirmation": "ОТКЛЮЧИТЬ ПИТАНИЕ 1.1",
            "operator": "asicadmin", "otp": "123456",
        }, ensure_ascii=False).encode("utf-8") + b"\\n"
        client, server = socket.socketpair()
        try:
            client.sendall(message)
            with patch(
                "power_devices.worker_unix_deny.verify_and_consume_otp",
                return_value=True,
            ), patch(
                "power_devices.worker_unix_deny.load_circuit_manifest",
                return_value={},
            ):
                answer = deny_request(
                    server, expected_uid=os.getuid(), journal=self.record,
                )
        finally:
            client.close()
            server.close()
        response = json.loads(answer)
        self.assertEqual(response["decision"], "BLOCKED")
        self.assertEqual(response["reason_codes"][0], "PHYSICAL_MAPPING_UNAVAILABLE")
        self.assertFalse(response["electrical_command_sent"])
        event = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertEqual(event["verified_operator"], "asicadmin")
        self.assertEqual(event["reason"], "PHYSICAL_MAPPING_UNAVAILABLE")
        self.assertNotIn("123456", json.dumps(event))

    def test_two_denials_append_without_overwriting(self):
        for reason in ("UNAUTHORIZED_PEER", "INVALID_IPC_MESSAGE"):
            self.record(peer_uid=999, reason=reason)
        rows = Path(self.path).read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            [json.loads(row)["reason"] for row in rows],
            ["UNAUTHORIZED_PEER", "INVALID_IPC_MESSAGE"],
        )

    def test_insecure_file_or_directory_denied(self):
        self.record(peer_uid=999, reason="INVALID_IPC_MESSAGE")
        os.chmod(self.path, 0o644)
        with self.assertRaises(WorkerJournalError):
            self.record(peer_uid=999, reason="INVALID_IPC_MESSAGE")
        os.chmod(self.path, 0o600)
        os.chmod(self.temp.name, 0o755)
        with self.assertRaises(WorkerJournalError):
            self.record(peer_uid=999, reason="INVALID_IPC_MESSAGE")

    def test_log_failure_cannot_return_successful_denial_response(self):
        def fail(**kw):
            raise WorkerJournalError("journal failed")
        client, server = socket.socketpair()
        try:
            client.sendall(PROPOSAL)
            with self.assertRaises(WorkerJournalError):
                deny_request(server, expected_uid=os.getuid(), journal=fail)
        finally:
            client.close()
            server.close()

    def test_rejects_unexpected_reason(self):
        with self.assertRaises(WorkerJournalError):
            self.record(peer_uid=999, reason="DISPATCH_APPROVED")

    def test_journal_does_not_import_live_cloud_transport(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "app/power_devices/worker_denial_journal.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("https_transport", source)
        self.assertNotIn("tuya_cloud", source)
        self.assertNotIn("access_secret", source)


if __name__ == "__main__":
    unittest.main()
