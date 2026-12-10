"""M4d/3 sealed-runtime export tests. No systemctl or hardware access."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from module_sdk.power_runtime_export import (
    RuntimeExportError, export_power_runtime,
)

DIGEST = "a" * 64
PAYLOAD = b"print('never executed by export')\n"


class PowerRuntimeExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source_root = self.root / "source"
        self.exec_root = self.root / "runtime"
        self.source = self.source_root / "power" / DIGEST
        self.source.mkdir(parents=True)
        self.file = self.source / "main.py"
        self.file.write_bytes(PAYLOAD)
        self.file.chmod(0o400)
        evidence = {
            "schema": 1, "id": "org.openasicmanager.power",
            "slug": "power", "version": "0.12.0",
            "publisher": "oam.official", "package_sha256": DIGEST,
            "files": {"main.py": hashlib.sha256(PAYLOAD).hexdigest()},
        }
        self.manifest = self.source / ".oam-install-evidence.json"
        self.manifest.write_text(json.dumps(evidence), encoding="utf-8")
        self.manifest.chmod(0o400)
        self.source.chmod(0o500)
        (self.source_root / "power").chmod(0o700)
        self.source_root.chmod(0o700)
        self.exec_root.mkdir(mode=0o755)
        self.target_parent = self.exec_root / "power"
        self.target_parent.mkdir(mode=0o750)
        self.uid, self.gid = os.geteuid(), os.getegid()

    def export(self):
        # This test isolates filesystem copy mechanics from signature
        # verification, whose full tests are in M4c and M4d/1.
        with patch("module_sdk.power_runtime_export.verify_installed_version",
                   return_value={"module_id": "org.openasicmanager.power"}):
            return export_power_runtime(
                digest=DIGEST, source_root=self.source_root,
                exec_root=self.exec_root, owner_uid=self.uid,
                module_gid=self.gid,
            )

    def test_digest_pinned_export_is_read_only_without_exec(self):
        result = self.export()
        self.assertFalse(result["systemd_started"])
        self.assertFalse(result["hardware_dispatch"])
        target = Path(result["path"])
        self.assertEqual(target.name, DIGEST)
        self.assertEqual((target / "main.py").read_bytes(), PAYLOAD)
        self.assertEqual(target.stat().st_mode & 0o777, 0o550)
        self.assertEqual((target / "main.py").stat().st_mode & 0o777, 0o440)
        self.assertEqual((target / "main.py").stat().st_mode & 0o111, 0)

    def test_existing_version_is_not_replaced(self):
        first = self.export()
        with self.assertRaises(RuntimeExportError):
            self.export()
        self.assertEqual((Path(first["path"]) / "main.py").read_bytes(), PAYLOAD)

    def test_modified_source_blocks_publication(self):
        self.file.chmod(0o600)
        self.file.write_bytes(b"tampered!")
        self.file.chmod(0o400)
        with self.assertRaises(RuntimeExportError):
            self.export()
        self.assertFalse((self.target_parent / DIGEST).exists())

    def test_target_symlink_not_overwritten(self):
        (self.target_parent / DIGEST).symlink_to(self.source)
        with self.assertRaises(RuntimeExportError):
            self.export()
        self.assertTrue((self.target_parent / DIGEST).is_symlink())

    def test_unsafe_anchor_permissions_rejected(self):
        self.target_parent.chmod(0o777)
        with self.assertRaises(RuntimeExportError):
            self.export()
        self.assertFalse((self.target_parent / DIGEST).exists())

    def test_invalid_digest_rejected(self):
        with patch("module_sdk.power_runtime_export.verify_installed_version") as inspect:
            with self.assertRaises(RuntimeExportError):
                export_power_runtime(
                    digest="../unsafe", source_root=self.source_root,
                    exec_root=self.exec_root, owner_uid=self.uid,
                    module_gid=self.gid,
                )
        inspect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
