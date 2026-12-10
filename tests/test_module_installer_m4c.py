"""M4c installer acceptance: no actuation, subprocess, or systemd operations."""
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from types import SimpleNamespace

from module_sdk.installer import install_signed_snapshot, ModuleInstallError


MANIFEST = {
    "schema": 1, "id": "org.openasicmanager.power", "slug": "power",
    "name": "Power", "version": "0.12.0", "vendor": "OpenASICManager",
    "core_api": ">=1.0,<2.0", "kind": "isolated-service",
    "entry": {"route_prefix": "/modules/power",
              "upstream": "unix:/run/openasicmanager-modules/power/http.sock"},
    "navigation": [{"title": "Power", "path": "/modules/power", "icon": "power"}],
    "permissions": ["power.circuits.read", "power.circuits.switch"],
    "health": {"path": "/internal/health"}
}


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.archive = self.root / "package.zip"
        self.signature = self.root / "signed.json"
        self.install_root = self.root / "installed"
        self.write_zip({"module.json": json.dumps(MANIFEST), "service.py": "print('not executed')\n"})

    def write_zip(self, entries):
        with zipfile.ZipFile(self.archive, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for name, body in entries.items():
                z.writestr(name, body)

    def verify(self, path, signature, **kwargs):
        digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        return SimpleNamespace(
            module_id="org.openasicmanager.power", slug="power",
            version="0.12.0", package_sha256=digest, publisher="oam.official"
        )

    def install(self):
        with patch("module_sdk.installer.verify_signed_package", side_effect=self.verify):
            return install_signed_snapshot(
                self.archive, self.signature, root=self.install_root,
                owner_uid=os.geteuid()
            )

    def test_signed_snapshot_is_non_executable_and_hash_bound(self):
        result = self.install()
        self.assertFalse(result["active"])
        folder = Path(result["path"])
        self.assertEqual((folder / "service.py").read_text(), "print('not executed')\n")
        self.assertEqual((folder / "service.py").stat().st_mode & 0o111, 0)
        index = json.loads((folder / ".oam-install-evidence.json").read_text())
        self.assertEqual(index["package_sha256"], result["digest"])
        self.assertEqual(index["files"]["service.py"],
                         hashlib.sha256(b"print('not executed')\n").hexdigest())

    def test_reinstall_does_not_replace_existing_files(self):
        first = self.install()
        with self.assertRaises(ModuleInstallError):
            self.install()
        self.assertEqual(Path(first["path"], "service.py").read_text(),
                         "print('not executed')\n")

    def test_traversal_rejected_without_publishing(self):
        self.write_zip({"module.json": json.dumps(MANIFEST),
                        "../outside.py": "evil"})
        with self.assertRaises(ModuleInstallError):
            self.install()
        self.assertFalse((self.install_root / "power").exists())

    def test_modified_manifest_identity_rejected(self):
        invalid = dict(MANIFEST, slug="cameras")
        self.write_zip({"module.json": json.dumps(invalid)})
        with self.assertRaises(ModuleInstallError):
            self.install()

    def test_untrusted_signature_fails_before_extraction(self):
        with patch("module_sdk.installer.verify_signed_package",
                   side_effect=ValueError("not trusted")):
            with self.assertRaises(ModuleInstallError):
                install_signed_snapshot(self.archive, self.signature,
                                        root=self.install_root,
                                        owner_uid=os.geteuid())
        self.assertFalse((self.install_root / "power").exists())


if __name__ == "__main__":
    unittest.main()
