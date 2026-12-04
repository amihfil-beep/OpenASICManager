"""Local package preflight: NEVER extract, install or execute third-party code."""
import io
import json
from pathlib import Path
import stat
import tempfile
import unittest
import zipfile

from module_sdk.package import inspect_package, InvalidModulePackage

ROOT=Path(__file__).resolve().parents[1]
POWER=json.loads((ROOT/"docs/architecture/examples/power.module.json").read_text(
    encoding="utf-8"
))


class PackagePreflightTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/"plugin.zip"

    def make_zip(self, extras=None, manifest=None, mode=zipfile.ZIP_DEFLATED):
        with zipfile.ZipFile(self.path,"w",compression=mode) as archive:
            if manifest is not False:
                doc=POWER if manifest is None else manifest
                archive.writestr("module.json",json.dumps(doc,ensure_ascii=False))
            for key, data in (extras or []):
                archive.writestr(key,data)
        return self.path

    def test_valid_power_package_does_not_activate(self):
        self.make_zip([("README.md","Module package example")])
        meta=inspect_package(self.path)
        self.assertEqual(meta.module_id,"org.openasicmanager.power")
        self.assertEqual(meta.slug,"power")
        self.assertEqual(meta.version,"0.12.0")
        self.assertEqual(len(meta.sha256),64)
        self.assertFalse(meta.signed)
        self.assertFalse(meta.executable)

    def test_rejects_path_traversal_and_external_locations(self):
        for name in ("../escape", "/etc/passwd","data/../../tmp",
                     "C:\\windows\\evil.exe","./module.bin","data//junk"):
            with self.subTest(name=name):
                self.make_zip([(name,b"bad")])
                with self.assertRaises(InvalidModulePackage):
                    inspect_package(self.path)

    def test_rejects_duplicate_entries(self):
        self.make_zip([("module.json",json.dumps(POWER))])
        with self.assertRaisesRegex(InvalidModulePackage,"Duplicate"):
            inspect_package(self.path)

    def test_rejects_symlink_entry(self):
        info=zipfile.ZipInfo("link")
        info.create_system=3
        info.external_attr=(stat.S_IFLNK|0o777)<<16
        self.make_zip([(info,"/etc/passwd")])
        with self.assertRaisesRegex(InvalidModulePackage,"Links"):
            inspect_package(self.path)

    def test_rejects_compression_bomb(self):
        self.make_zip([("bomb.txt",b"A"*200000)])
        with self.assertRaisesRegex(InvalidModulePackage,"compression"):
            inspect_package(self.path)

    def test_rejects_absent_invalid_and_oversized_manifest(self):
        self.make_zip([("README.md","no manifest")],manifest=False)
        with self.assertRaisesRegex(InvalidModulePackage,"Missing"):
            inspect_package(self.path)
        self.make_zip(manifest={"schema":1,"id":"bad"})
        with self.assertRaisesRegex(InvalidModulePackage,"Invalid module manifest"):
            inspect_package(self.path)
        huge=dict(POWER)
        huge["name"]="x"*20000
        self.make_zip(manifest=huge)
        with self.assertRaisesRegex(InvalidModulePackage,"Invalid module.json"):
            inspect_package(self.path)

    def test_rejects_invalid_archive_and_symlink_archive(self):
        self.path.write_bytes(b"not-a-zip")
        with self.assertRaises(InvalidModulePackage):
            inspect_package(self.path)
        reference=self.path.with_name("link.zip")
        reference.symlink_to(self.path)
        with self.assertRaises(InvalidModulePackage):
            inspect_package(reference)

    def test_rejects_too_many_members(self):
        self.make_zip([(f"file{i:03d}.txt","x") for i in range(129)])
        with self.assertRaisesRegex(InvalidModulePackage,"entry count"):
            inspect_package(self.path)

    def test_cannot_infer_trust_from_zip_filename_or_manifest(self):
        self.make_zip([("signature.txt","CLAIMED-SIGNED")])
        item=inspect_package(self.path)
        self.assertFalse(item.signed)
        self.assertFalse(item.executable)


if __name__=="__main__":
    unittest.main()
