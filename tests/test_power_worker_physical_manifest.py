"""Physical mapping tests; all data is synthetic, never real hardware."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from power_devices.worker_physical_manifest import (
    PhysicalManifestError, load_circuit_manifest, mapping_fingerprint,
)


def entry(label="1.1", device="abcdef123456", miner_ids=None):
    return {
        "label": label,
        "tuya_device_id": device,
        "switch_code": "switch",
        "miner_ids": [11, 12] if miner_ids is None else miner_ids,
        "recorded_by": "onsite-technician",
        "recorded_at": 1796210010,
        "manual_recovery_ref": "CABINET-A breaker label 1.1",
    }


class PhysicalMappingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "circuits.json"

    def load(self, entries):
        self.path.write_text(
            json.dumps({"schema": 1, "circuits": entries}),
            encoding="utf-8",
        )
        os.chmod(self.path, 0o600)
        return load_circuit_manifest(str(self.path))

    def test_strict_mapping_is_not_physical_authorization(self):
        result = self.load([entry()])
        self.assertEqual(list(result), ["1.1"])
        self.assertEqual(result["1.1"].miner_ids, (11, 12))
        self.assertFalse(result["1.1"].physical_verified)
        self.assertRegex(mapping_fingerprint(result["1.1"]), r"^[a-f0-9]{64}$")

    def test_missing_manifest_denied(self):
        with self.assertRaises(PhysicalManifestError):
            load_circuit_manifest(str(self.path))

    def test_world_readable_manifest_denied(self):
        self.load([entry()])
        os.chmod(self.path, 0o644)
        with self.assertRaises(PhysicalManifestError):
            load_circuit_manifest(str(self.path))

    def test_symlink_manifest_denied(self):
        original = self.path.with_name("original.json")
        self.load([entry()])
        self.path.rename(original)
        self.path.symlink_to(original)
        with self.assertRaises(PhysicalManifestError):
            load_circuit_manifest(str(self.path))

    def test_duplicate_device_or_miner_is_denied(self):
        for other in (
            entry("1.2", "abcdef123456", [99]),
            entry("1.2", "uvwxyz123456", [11]),
        ):
            with self.subTest(other=other["label"] + other["tuya_device_id"]):
                with self.assertRaises(PhysicalManifestError):
                    self.load([entry(), other])

    def test_missing_real_asic_membership_denied(self):
        with self.assertRaises(PhysicalManifestError):
            self.load([entry(miner_ids=[])])

    def test_arbitrary_browser_like_authorization_fields_denied(self):
        altered = entry()
        altered["physical_verified"] = True
        with self.assertRaises(PhysicalManifestError):
            self.load([altered])

    def test_fingerprint_changes_with_miner_membership(self):
        a = self.load([entry(miner_ids=[11])])["1.1"]
        b = self.load([entry(miner_ids=[12])])["1.1"]
        self.assertNotEqual(mapping_fingerprint(a), mapping_fingerprint(b))


if __name__ == "__main__":
    unittest.main()
