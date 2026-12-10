"""M4b isolated server and durable journal tests. No manufacturer access."""
import json
import sqlite3
import struct
import tempfile
import threading
import unittest
from pathlib import Path

from module_sdk.power_storage.repository import PowerJournal, PowerLedgerError
from module_sdk.power_service import PowerServerError, serve_connection


REQUEST = {
    "version": 1,
    "request_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    "device": "1.1",
    "action": "OFF",
    "actor": "asicadmin",
}


class MockConnection:
    def __init__(self, request=REQUEST, uid=2027):
        self.payload = json.dumps(request).encode() + b"\n"
        self.uid = uid
        self.sent = []
        self.timeout = None

    def settimeout(self, value):
        self.timeout = value

    def getsockopt(self, level, option, size):
        return struct.pack("3i", 222, self.uid, 222)

    def recv(self, size):
        payload, self.payload = self.payload[:size], self.payload[size:]
        return payload

    def sendall(self, value):
        self.sent.append(value)


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "journal.db"
        self.journal = PowerJournal(self.path)
        self.journal.initialize()

    def test_request_survives_restart_no_replay(self):
        self.assertEqual(self.journal.reserve(REQUEST), (True, "UNKNOWN"))
        self.assertEqual(PowerJournal(self.path).reserve(REQUEST), (False, "UNKNOWN"))
        self.assertEqual(self.journal.get(REQUEST["request_id"])["status"], "PENDING")

    def test_completed_request_is_never_reexecuted(self):
        self.assertEqual(self.journal.reserve(REQUEST), (True, "UNKNOWN"))
        self.journal.complete(REQUEST["request_id"], "BLOCKED")
        self.assertEqual(self.journal.reserve(REQUEST), (False, "BLOCKED"))
        with self.assertRaises(PowerLedgerError):
            self.journal.complete(REQUEST["request_id"], "REPORTED_TARGET")

    def test_changed_payload_same_id_is_refused(self):
        self.journal.reserve(REQUEST)
        altered = dict(REQUEST, action="ON")
        with self.assertRaises(PowerLedgerError):
            self.journal.reserve(altered)

    def test_absent_1_15_circuit_never_reserved(self):
        missing = dict(REQUEST, device="1.15")
        with self.assertRaises(PowerLedgerError):
            self.journal.reserve(missing)
        self.assertIsNone(self.journal.get(REQUEST["request_id"]))

    def test_bad_actor_never_reserved(self):
        with self.assertRaises(PowerLedgerError):
            self.journal.reserve(dict(REQUEST, actor="engineer"))
        self.assertIsNone(self.journal.get(REQUEST["request_id"]))

    def test_concurrent_duplicate_only_one_reserves(self):
        barrier = threading.Barrier(2)
        results = []
        errors = []

        def operation():
            try:
                barrier.wait(timeout=5)
                results.append(PowerJournal(self.path).reserve(REQUEST))
            except Exception as exc:
                errors.append(exc)

        workers = [threading.Thread(target=operation) for _ in range(2)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=10)
        self.assertFalse(errors)
        self.assertEqual(sorted(results), [(False, "UNKNOWN"), (True, "UNKNOWN")])

    def test_service_is_dry_run_and_durable(self):
        conn = MockConnection()
        self.assertEqual(serve_connection(conn, journal=self.journal,
                                          expected_core_uid=2027), "BLOCKED")
        self.assertEqual(json.loads(conn.sent[0])["decision"], "BLOCKED")
        self.assertEqual(self.journal.get(REQUEST["request_id"])["status"], "FINAL")
        duplicate = MockConnection()
        self.assertEqual(serve_connection(duplicate, journal=self.journal,
                                          expected_core_uid=2027), "BLOCKED")

    def test_unknown_peer_rejected_without_journal_write(self):
        conn = MockConnection(uid=999)
        with self.assertRaises(PowerServerError):
            serve_connection(conn, journal=self.journal, expected_core_uid=2027)
        self.assertFalse(conn.sent)
        self.assertIsNone(self.journal.get(REQUEST["request_id"]))

    def test_invalid_framing_rejected(self):
        conn = MockConnection()
        conn.payload = b"{}\n{}\n"
        with self.assertRaises(PowerServerError):
            serve_connection(conn, journal=self.journal, expected_core_uid=2027)
        self.assertIsNone(self.journal.get(REQUEST["request_id"]))


if __name__ == "__main__":
    unittest.main()
