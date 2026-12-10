"""M4d preflight acceptance — no systemd or hardware operations."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

from module_sdk.runtime_binding import ModuleBindingError, verify_installed_version


DIGEST = "a" * 64


class RuntimeBindingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "runtime"
        self.root.mkdir(mode=0o700)
        (self.root / "power").mkdir(mode=0o700)
        self.folder = self.root / "power" / DIGEST
        self.folder.mkdir(mode=0o700)
        data = b"safe test file\n"
        self.file = self.folder / "service.py"
        self.file.write_bytes(data)
        self.file.chmod(0o400)
        index = {"schema": 1, "id": "org.openasicmanager.power",
                 "slug": "power", "version": "0.12.0",
                 "package_sha256": DIGEST, "publisher": "oam.official",
                 "files": {"service.py": hashlib.sha256(data).hexdigest()}}
        self.evidence = self.folder / ".oam-install-evidence.json"
        self.evidence.write_text(json.dumps(index), encoding="utf-8")
        self.evidence.chmod(0o400)
        self.folder.chmod(0o500)

    def verify(self, **kw):
        return verify_installed_version(
            slug="power", digest=DIGEST, root=self.root,
            owner_uid=os.geteuid(), **kw
        )

    def test_exact_hashes_and_identity(self):
        result = self.verify()
        self.assertFalse(result["ready_to_execute"])
        self.assertEqual(result["verified_files"], 1)

    def test_changed_payload_refused(self):
        self.file.chmod(0o600)
        self.file.write_bytes(b"modified\n")
        self.file.chmod(0o400)
        with self.assertRaises(ModuleBindingError):
            self.verify()

    def test_unrecorded_file_refused(self):
        rogue = self.folder / "rogue.py"
        self.folder.chmod(0o700)
        rogue.write_text("rogue")
        rogue.chmod(0o400)
        self.folder.chmod(0o500)
        with self.assertRaises(ModuleBindingError):
            self.verify()

    def test_symlink_refused(self):
        self.folder.chmod(0o700)
        self.file.unlink()
        self.file.symlink_to(self.evidence)
        self.folder.chmod(0o500)
        with self.assertRaises(ModuleBindingError):
            self.verify()

    def test_bad_directory_mode_refused(self):
        self.folder.chmod(0o700)
        with self.assertRaises(ModuleBindingError):
            self.verify()

    def test_mismatching_digest_refused(self):
        with self.assertRaises(ModuleBindingError):
            verify_installed_version(slug="power", digest="b" * 64,
                                     root=self.root, owner_uid=os.geteuid())

    def test_missing_evidence_refused(self):
        self.folder.chmod(0o700)
        self.evidence.unlink()
        self.folder.chmod(0o500)
        with self.assertRaises(ModuleBindingError):
            self.verify()

    def test_invalid_slug_refused(self):
        with self.assertRaises(ModuleBindingError):
            verify_installed_version(slug="../power", digest=DIGEST,
                                     root=self.root, owner_uid=os.geteuid())


if __name__ == "__main__":
    unittest.main()
