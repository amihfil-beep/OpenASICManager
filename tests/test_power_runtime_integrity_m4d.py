"""M4d runtime integrity acceptance, without starting systemd or hardware."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

from module_sdk.power_runtime_integrity import (
    PowerRuntimeIntegrityError, verify_power_runtime,
)

DIGEST = "a" * 64
PAYLOAD = b"no executable side effects\n"


class RuntimeIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "exec"
        self.root.mkdir(mode=0o755)
        self.base = self.root / "power"
        self.base.mkdir(mode=0o750)
        self.folder = self.base / DIGEST
        self.folder.mkdir(mode=0o750)
        self.file = self.folder / "main.py"
        self.file.write_bytes(PAYLOAD)
        self.file.chmod(0o440)
        index = {"schema": 1, "id": "org.openasicmanager.power",
                 "slug": "power", "version": "0.12.0",
                 "publisher": "oam.official", "package_sha256": DIGEST,
                 "files": {"main.py": hashlib.sha256(PAYLOAD).hexdigest()}}
        self.evidence = self.folder / ".oam-install-evidence.json"
        self.evidence.write_text(json.dumps(index), encoding="utf-8")
        self.evidence.chmod(0o440)
        self.folder.chmod(0o550)
        self.uid, self.gid = os.geteuid(), os.getegid()

    def verify(self, digest=DIGEST):
        return verify_power_runtime(digest=digest, exec_root=self.root,
                                    owner_uid=self.uid, module_gid=self.gid)

    def test_exact_package_is_verified_but_not_activated(self):
        result = self.verify()
        self.assertTrue(result["runtime_verified"])
        self.assertFalse(result["activation_authorized"])
        self.assertFalse(result["hardware_dispatch"])

    def test_modified_bytes_rejected(self):
        self.file.chmod(0o640)
        self.file.write_bytes(b"tampered")
        self.file.chmod(0o440)
        with self.assertRaises(PowerRuntimeIntegrityError):
            self.verify()

    def test_wrong_permissions_rejected(self):
        self.file.chmod(0o660)
        with self.assertRaises(PowerRuntimeIntegrityError):
            self.verify()

    def test_symlink_rejected(self):
        self.folder.chmod(0o750)
        self.file.unlink()
        self.file.symlink_to(self.evidence)
        self.folder.chmod(0o550)
        with self.assertRaises(PowerRuntimeIntegrityError):
            self.verify()

    def test_extra_file_rejected(self):
        self.folder.chmod(0o750)
        extra = self.folder / "extra.py"
        extra.write_text("extra")
        extra.chmod(0o440)
        self.folder.chmod(0o550)
        with self.assertRaises(PowerRuntimeIntegrityError):
            self.verify()

    def test_missing_file_rejected(self):
        self.folder.chmod(0o750)
        self.file.unlink()
        self.folder.chmod(0o550)
        with self.assertRaises(PowerRuntimeIntegrityError):
            self.verify()

    def test_wrong_digest_rejected(self):
        with self.assertRaises(PowerRuntimeIntegrityError):
            self.verify(digest="b"*64)

    def test_unsafe_parent_rejected(self):
        self.base.chmod(0o770)
        with self.assertRaises(PowerRuntimeIntegrityError):
            self.verify()


if __name__ == "__main__":
    unittest.main()
