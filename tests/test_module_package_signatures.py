"""Publisher signature test suite: no network or device actions."""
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

from module_sdk.signatures import (
    ModuleTrustError, load_publishers, signed_payload, verify_signed_package,
)

ROOT=Path(__file__).resolve().parents[1]
POWER=json.loads((ROOT/"docs/architecture/examples/power.module.json").read_text(
    encoding="utf-8"
))


class SignedPackageTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base=Path(temp.name)
        self.archive=base/"power.zip"
        self.trust=base/"publishers.json"
        self.sig=base/"power.sig.json"
        self.private=Ed25519PrivateKey.generate()
        self.public=self.private.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        with zipfile.ZipFile(self.archive,"w",compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("module.json",json.dumps(POWER,ensure_ascii=False))
            z.writestr("README.md","Test package")
        self.publisher="org.openasicmanager"
        self.uid=os.geteuid()
        self.write_trust()
        self.write_signature()

    def save(self,path,document):
        path.write_text(json.dumps(document,ensure_ascii=False),encoding="utf-8")
        path.chmod(0o600)

    def write_trust(self,module_ids=None,key=None):
        self.save(self.trust,{
            "schema":1,"publishers":[{
                "id":self.publisher,
                "public_key":base64.b64encode(self.public if key is None else key).decode(),
                "module_ids":module_ids if module_ids is not None
                    else ["org.openasicmanager.power"],
            }],
        })

    def write_signature(self,sha=None,private=None):
        digest=sha or hashlib.sha256(self.archive.read_bytes()).hexdigest()
        payload=signed_payload(publisher=self.publisher,
                module_id=POWER["id"],package_sha256=digest)
        signature=(private or self.private).sign(payload)
        self.save(self.sig,{
            "schema":1,"publisher":self.publisher,
            "module_id":POWER["id"],"sha256":digest,
            "signature":base64.b64encode(signature).decode(),
        })

    def verify(self):
        return verify_signed_package(
            self.archive,self.sig,trust_path=self.trust,
            trust_owner_uid=self.uid,
        )

    def test_correct_signature_binds_whole_package_and_module(self):
        result=self.verify()
        self.assertTrue(result.verified)
        self.assertFalse(result.executable)
        self.assertEqual(result.publisher,"org.openasicmanager")
        self.assertEqual(result.module_id,"org.openasicmanager.power")
        self.assertEqual(len(result.publisher_key_sha256),64)

    def test_mutated_zip_denied_even_with_original_signature(self):
        with zipfile.ZipFile(self.archive,"a") as z:
            z.writestr("malicious.txt","changed")
        with self.assertRaisesRegex(ModuleTrustError,"identity mismatch"):
            self.verify()

    def test_wrong_signing_key_rejected(self):
        different=Ed25519PrivateKey.generate()
        self.write_signature(private=different)
        with self.assertRaisesRegex(ModuleTrustError,"verification failed"):
            self.verify()

    def test_publisher_module_allowlist_enforced(self):
        self.write_trust(module_ids=["com.example.cameras"])
        with self.assertRaisesRegex(ModuleTrustError,"cannot sign"):
            self.verify()

    def test_unknown_publisher_rejected(self):
        data=json.loads(self.trust.read_text())
        data["publishers"][0]["id"]="com.example.stranger"
        self.save(self.trust,data)
        with self.assertRaisesRegex(ModuleTrustError,"not trusted"):
            self.verify()

    def test_world_readable_trust_and_signature_denied(self):
        self.trust.chmod(0o644)
        with self.assertRaises(ModuleTrustError):
            self.verify()
        self.trust.chmod(0o600)
        self.sig.chmod(0o644)
        with self.assertRaises(ModuleTrustError):
            self.verify()

    def test_symlink_trust_and_signature_denied(self):
        link=self.trust.with_name("trust-link")
        link.symlink_to(self.trust)
        with self.assertRaises(ModuleTrustError):
            verify_signed_package(self.archive,self.sig,trust_path=link,
                                  trust_owner_uid=self.uid)
        link2=self.sig.with_name("signature-link")
        link2.symlink_to(self.sig)
        with self.assertRaises(ModuleTrustError):
            verify_signed_package(self.archive,link2,trust_path=self.trust,
                                  trust_owner_uid=self.uid)

    def test_invalid_key_signature_and_schema_denied(self):
        original=json.loads(self.trust.read_text())
        original["publishers"][0]["public_key"]="A"
        self.save(self.trust,original)
        with self.assertRaises(ModuleTrustError):
            self.verify()
        self.write_trust()
        document=json.loads(self.sig.read_text())
        document["schema"]=2
        self.save(self.sig,document)
        with self.assertRaises(ModuleTrustError):
            self.verify()

    def test_refuses_duplicate_publisher_json_keys(self):
        self.trust.write_text('{"schema":1,"schema":1,"publishers":[]}')
        self.trust.chmod(0o600)
        with self.assertRaises(ModuleTrustError):
            load_publishers(self.trust,owner_uid=self.uid)

    def test_signature_is_not_execution_or_grant(self):
        verified=self.verify()
        self.assertFalse(verified.executable)
        self.assertNotIn("permissions",verified.__dict__)
        self.assertNotIn("path",verified.__dict__)


if __name__=="__main__":
    unittest.main()
