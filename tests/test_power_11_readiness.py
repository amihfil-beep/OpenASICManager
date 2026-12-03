"""Readiness diagnostic must never allow power or disclose Tuya secrets."""
import importlib.util
from pathlib import Path
import tempfile
import sqlite3
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/power-1_1-readiness.py"
spec = importlib.util.spec_from_file_location("power_1_1_readiness", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Power11ReadinessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db_path = str(Path(tmp.name) / "miners.db")
        with sqlite3.connect(self.db_path) as connection:
            connection.executescript("""
                CREATE TABLE miners (
                    id INTEGER PRIMARY KEY, name TEXT, ip TEXT UNIQUE,
                    enabled INTEGER, last_state TEXT, last_seen INTEGER
                );
                CREATE TABLE control_jobs (
                    id INTEGER PRIMARY KEY, miner_id INTEGER,
                    status TEXT, action TEXT
                );
                INSERT INTO miners VALUES
                    (120, 'Mining ASIC 81', '192.168.1.81', 1, 'RUNNING', 1796210010);
                INSERT INTO control_jobs VALUES
                    (44,120,'RUNNING','set_mode');
            """)
        self.cache_path = str(Path(tmp.name) / "missing-cache.json")

    def test_exact_address_found_without_claiming_safe_operation(self):
        report = module.preflight(
            db_path=self.db_path, cache_path=self.cache_path,
            now=1796210020,
        )
        self.assertEqual(report["miner"]["id"], 120)
        self.assertEqual(report["miner"]["ip"], "192.168.1.81")
        self.assertEqual(report["miner"]["active_job_ids"], [44])
        self.assertEqual(report["cloud_snapshot_status"], "BREAKER_NOT_IN_CACHE")
        self.assertFalse(report["power_control_permitted"])
        self.assertFalse(report["electrical_command_sent"])

    def test_missing_database_does_not_invent_miner_id(self):
        report = module.preflight(
            db_path=self.db_path + ".missing",
            cache_path=self.cache_path,
            now=1796210020,
        )
        self.assertIsNone(report["miner"])
        self.assertEqual(report["miner_lookup_status"], "UNAVAILABLE_OR_AMBIGUOUS")
        self.assertFalse(report["power_control_permitted"])

    def test_no_tuya_cloud_or_power_sender_import(self):
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("TuyaSingleCommandHTTPS", source)
        self.assertNotIn("send_once(", source)
        self.assertNotIn("urlopen(", source)
        self.assertNotIn("requests.post(", source)
        self.assertNotIn("get_token(", source)


if __name__ == "__main__":
    unittest.main()
