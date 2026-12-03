"""Read-only mapping of ASIC IP to internal miner record and queued jobs."""
import os
import sqlite3
import tempfile
import unittest

from power_devices.miner_link_diagnostic import (
    MinerMappingError, inspect_miner_by_ip,
)


class MinerMappingTests(unittest.TestCase):
    def setUp(self):
        file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.path = file.name
        file.close()
        self.addCleanup(lambda: os.path.exists(self.path) and os.unlink(self.path))
        with sqlite3.connect(self.path) as db:
            db.executescript("""
                CREATE TABLE miners (
                    id INTEGER PRIMARY KEY,
                    name TEXT,
                    ip TEXT UNIQUE,
                    enabled INTEGER,
                    last_state TEXT,
                    last_seen INTEGER
                );
                CREATE TABLE control_jobs (
                    id INTEGER PRIMARY KEY,
                    miner_id INTEGER,
                    status TEXT,
                    action TEXT
                );
                INSERT INTO miners VALUES (
                    137, 'ASIC 81', '192.168.1.81', 1, 'RUNNING', 1796210010
                );
                INSERT INTO control_jobs VALUES (6,137,'COMPLETED','pause');
            """)

    def test_exact_ip_does_not_assume_id_81(self):
        answer = inspect_miner_by_ip(self.path, "192.168.1.81")
        self.assertEqual(answer["miner_id"], 137)
        self.assertEqual(answer["ip"], "192.168.1.81")
        self.assertEqual(answer["active_job_count"], 0)
        self.assertFalse(answer["safe_to_switch"])

    def test_active_job_visible_but_never_authorizes_power(self):
        with sqlite3.connect(self.path) as db:
            db.execute(
                "INSERT INTO control_jobs VALUES (7,137,'QUEUED','reboot')"
            )
        answer = inspect_miner_by_ip(self.path, "192.168.1.81")
        self.assertEqual(answer["active_job_ids"], [7])
        self.assertFalse(answer["safe_to_switch"])

    def test_unknown_ip_does_not_guess_miner(self):
        with self.assertRaises(MinerMappingError):
            inspect_miner_by_ip(self.path, "192.168.1.82")

    def test_no_database_mutations(self):
        inspect_miner_by_ip(self.path, "192.168.1.81")
        with sqlite3.connect(self.path) as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM control_jobs").fetchone()[0],
                1,
            )

    def test_invalid_ipv4_denied(self):
        for ip in ("81", "192.168.1.081", "192.168.1.81;DROP", "::1"):
            with self.subTest(ip=ip), self.assertRaises(MinerMappingError):
                inspect_miner_by_ip(self.path, ip)


if __name__ == "__main__":
    unittest.main()
