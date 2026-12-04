"""Signed package vault acceptance (offline, no execution)."""
import base64
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
import zipfile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from module_sdk.signatures import signed_payload
from module_sdk.staging import (
    ModuleStagingError, inspect_staged_package, stage_signed_package,
)

ROOT=Path(__file__).resolve().parents[1]
POWER=json.loads((ROOT/"docs/architecture/examples/power.module.json").read_text(
    encoding="utf-8"
))


class StagingTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base=Path(temp.name)
        self.vault=base/"vault"
        self.trust=base/"publishers.json"
        self.sig=base/"power.sig.json"
        self.archive=base/"power.zip"
        self.private=Ed25519PrivateKey.generate()
        self.uid=os.geteuid()
        with zipfile.ZipFile(self.archive,"w") as z:
            z.writestr("module.json",json.dumps(POWER,ensure_ascii=False))
        self.save(self.trust,{
            "schema":1,"publishers":[{
                "id":"org.openasicmanager",
                "public_key":base64.b64encode(
                    self.private.public_key().public_bytes(
                        serialization.Encoding.Raw,
                        serialization.PublicFormat.Raw,
                    )).decode("ascii"),
                "module_ids":["org.openasicmanager.power"],
            }],
        })
        digest=hashlib.sha256(self.archive.read_bytes()).hexdigest()
        payload=signed_payload(publisher="org.openasicmanager",
                               module_id=POWER["id"],package_sha256=digest)
        self.save(self.sig,{
            "schema":1,"publisher":"org.openasicmanager",
            "module_id":POWER["id"],"sha256":digest,
            "signature":base64.b64encode(self.private.sign(payload)).decode(),
        })

    def save(self,path,doc):
        path.write_text(json.dumps(doc),encoding="utf-8")
        path.chmod(0o600)

    def stage(self):
        return stage_signed_package(
            self.archive,self.sig,trust_path=self.trust,
            vault=self.vault,owner_uid=self.uid,
        )

    def test_valid_package_is_private_and_never_activated(self):
        result=self.stage()
        self.assertEqual(result.module_id,"org.openasicmanager.power")
        self.assertFalse(result.runtime_enabled)
        p=Path(result.package_path)
        self.assertEqual(p.stat().st_mode & 0o777,0o600)
        self.assertEqual(p.parent.stat().st_mode & 0o777,0o700)
        self.assertEqual(p.read_bytes(),self.archive.read_bytes())
        self.assertEqual(
            inspect_staged_package(p,self.sig,trust_path=self.trust,
                                   owner_uid=self.uid).version,
            "0.12.0",
        )

    def test_duplicate_package_does_not_overwrite(self):
        result=self.stage()
        before=Path(result.package_path).read_bytes()
        with self.assertRaises(ModuleStagingError):
            self.stage()
        self.assertEqual(Path(result.package_path).read_bytes(),before)

    def test_tampering_with_zip_rejected_and_no_partial_artifact(self):
        with zipfile.ZipFile(self.archive,"a") as z:
            z.writestr("tampered.txt","evil")
        with self.assertRaises(ModuleStagingError):
            self.stage()
        self.assertFalse(any(self.vault.iterdir()))

    def test_tampered_staged_archive_fails_reverification(self):
        result=self.stage()
        p=Path(result.package_path)
        p.write_bytes(b"not original signed bytes")
        with self.assertRaises(ModuleStagingError):
            inspect_staged_package(p,self.sig,trust_path=self.trust,
                                   owner_uid=self.uid)

    def test_untrusted_signature_rejected_without_publishing(self):
        self.sig.write_text("{}")
        self.sig.chmod(0o600)
        with self.assertRaises(ModuleStagingError):
            self.stage()
        self.assertFalse(any(self.vault.iterdir()))

    def test_untrusted_vault_mode_denied(self):
        self.vault.mkdir()
        self.vault.chmod(0o755)
        with self.assertRaises(ModuleStagingError):
            self.stage()

    def test_staged_path_is_not_executable_program(self):
        result=self.stage()
        self.assertEqual(Path(result.package_path).stat().st_mode & 0o111,0)
        self.assertNotIn("systemctl",(
            ROOT/"app/module_sdk/staging.py"
        ).read_text(encoding="utf-8"))


if __name__=="__main__":
    unittest.main()
