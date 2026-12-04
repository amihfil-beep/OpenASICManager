"""Publisher CLI integration test (offline, no real production keys)."""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from module_sdk.signatures import verify_signed_package

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/"scripts/openasicmanager-module-sign"
POWER=json.loads((ROOT/"docs/architecture/examples/power.module.json").read_text(
    encoding="utf-8"
))


class PublisherCLITests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home=Path(temp.name)
        self.private=home/"secret.pem"
        self.public=home/"public.base64"
        self.archive=home/"power.zip"
        self.sig=home/"power.signature.json"
        self.trust=home/"publishers.json"
        with zipfile.ZipFile(self.archive,"w") as archive:
            archive.writestr("module.json",json.dumps(POWER,ensure_ascii=False))

    def command(self,*args,ok=True):
        result=subprocess.run(
            [sys.executable,str(SCRIPT),*map(str,args)],
            cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            text=True,timeout=20,
        )
        if ok:
            self.assertEqual(result.returncode,0,result.stderr)
        else:
            self.assertNotEqual(result.returncode,0)
        return result

    def test_create_sign_and_verify_end_to_end(self):
        result=self.command("keygen","--private",self.private,
                            "--public",self.public)
        self.assertIn("keypair created",result.stdout)
        self.assertEqual(self.private.stat().st_mode & 0o777,0o600)
        self.assertEqual(self.public.stat().st_mode & 0o777,0o600)
        result=self.command(
            "sign","--private",self.private,"--archive",self.archive,
            "--publisher","org.openasicmanager","--output",self.sig,
        )
        self.assertIn("No package code was executed",result.stdout)
        self.assertEqual(self.sig.stat().st_mode & 0o777,0o600)
        self.trust.write_text(json.dumps({
            "schema":1,"publishers":[{
                "id":"org.openasicmanager",
                "public_key":self.public.read_text().strip(),
                "module_ids":["org.openasicmanager.power"],
            }],
        }),encoding="utf-8")
        self.trust.chmod(0o600)
        verified=verify_signed_package(
            self.archive,self.sig,trust_path=self.trust,
            trust_owner_uid=os.geteuid(),
        )
        self.assertTrue(verified.verified)
        self.assertFalse(verified.executable)

    def test_no_private_key_overwrite(self):
        self.command("keygen","--private",self.private,"--public",self.public)
        before=self.private.read_bytes()
        self.command("keygen","--private",self.private,"--public",self.public,
                     ok=False)
        self.assertEqual(self.private.read_bytes(),before)

    def test_invalid_module_publisher_denied(self):
        self.command("keygen","--private",self.private,"--public",self.public)
        self.command(
            "sign","--private",self.private,"--archive",self.archive,
            "--publisher","../danger","--output",self.sig,ok=False,
        )
        self.assertFalse(self.sig.exists())

    def test_no_world_readable_private_key(self):
        self.command("keygen","--private",self.private,"--public",self.public)
        self.private.chmod(0o644)
        self.command(
            "sign","--private",self.private,"--archive",self.archive,
            "--publisher","org.openasicmanager","--output",self.sig,ok=False,
        )
        self.assertFalse(self.sig.exists())


if __name__=="__main__":
    unittest.main()
