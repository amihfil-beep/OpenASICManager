"""Nonce ledger is private, replay-safe and never grants power permission."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from power_devices.worker_approval_nonce import (
    NonceLedgerError, consume_approval_nonce,
)


class ApprovalNonceLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name) / "private"
        self.directory.mkdir(mode=0o700)
        self.path = str(self.directory / "approval-nonces.sqlite3")
        self.base = dict(
            nonce="a" * 32,
            actor="asicadmin",
            device="1.1",
            action="OFF",
            now=1000,
            expires_at=1030,
            proof_verified=True,
            path=self.path,
        )

    def consume(self, **updates):
        opts = dict(self.base)
        opts.update(updates)
        return consume_approval_nonce(**opts)

    def test_consumed_but_power_not_authorized(self):
        result = self.consume()
        self.assertEqual(result["consumed"], True)
        self.assertIs(result["dispatchable"], False)
        self.assertIs(result["power_authorized"], False)
        with sqlite3.connect(self.path) as db:
            row = db.execute(
                "SELECT power_authorized FROM consumed_nonce"
            ).fetchone()
            self.assertEqual(row, (0,))
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_replay_denied_even_with_different_action(self):
        self.consume()
        with self.assertRaises(NonceLedgerError):
            self.consume(action="ON")
        with sqlite3.connect(self.path) as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM consumed_nonce").fetchone()[0],
                1,
            )

    def test_unverified_proof_does_not_consume(self):
        with self.assertRaises(NonceLedgerError):
            self.consume(proof_verified=False)
        self.assertFalse(Path(self.path).exists())

    def test_invalid_claims_rejected(self):
        for changes in (
            {"nonce": "x" * 32},
            {"actor": "bad actor"},
            {"device": "1.31"},
            {"action": "RESET"},
            {"now": 1030},
            {"expires_at": 1100},
            {"proof_verified": 1},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(NonceLedgerError):
                    self.consume(**changes)

    def test_concurrent_replay_has_exactly_one_winner(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(self.consume) for _ in range(8)]
            successes = 0
            failures = 0
            for future in futures:
                try:
                    result = future.result()
                    self.assertFalse(result["dispatchable"])
                    successes += 1
                except NonceLedgerError:
                    failures += 1
        self.assertEqual((successes, failures), (1, 7))

    def test_symlink_and_public_directory_denied(self):
        another = self.directory / "other.db"
        another.write_text("test", encoding="ascii")
        os.symlink(another, self.path)
        with self.assertRaises(NonceLedgerError):
            self.consume()
        Path(self.path).unlink()
        self.directory.chmod(0o755)
        with self.assertRaises(NonceLedgerError):
            self.consume()

    def test_append_only_trigger_prevents_reenabling_power(self):
        self.consume()
        with sqlite3.connect(self.path) as db:
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("UPDATE consumed_nonce SET power_authorized=1")
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("DELETE FROM consumed_nonce")


if __name__ == "__main__":
    unittest.main()
