"""Module SDK v1 contract checks; no plugin execution or server mutation."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from module_sdk.manifest import (
    InvalidModuleManifest, read_manifest, validate_manifest,
)

ROOT=Path(__file__).resolve().parents[1]
POWER=ROOT/"docs/architecture/examples/power.module.json"
CAMERAS=ROOT/"docs/architecture/examples/cameras.module.json"


class ModuleManifestV1Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.power=json.loads(POWER.read_text(encoding="utf-8"))
        cls.cameras=json.loads(CAMERAS.read_text(encoding="utf-8"))

    def reject(self, mutate):
        item=copy.deepcopy(self.power)
        mutate(item)
        with self.assertRaises(InvalidModuleManifest):
            validate_manifest(item)

    def test_examples_are_valid_and_do_not_execute_code(self):
        for path in (POWER,CAMERAS):
            with self.subTest(path=path):
                data=read_manifest(path)
                self.assertEqual(data["schema"],1)
                self.assertEqual(data["kind"],"isolated-service")

    def test_immutable_normalized_copy(self):
        value=validate_manifest(self.power)
        self.assertEqual(value,self.power)
        value["navigation"][0]["title"]="Changed"
        self.assertEqual(self.power["navigation"][0]["title"],"Электропитание")

    def test_no_unknown_keys_or_secrets_in_manifest(self):
        self.reject(lambda x: x.update({"client_secret":"forbidden"}))
        self.reject(lambda x: x.pop("permissions"))
        self.reject(lambda x: x["entry"].update({"password":"forbidden"}))

    def test_schema_version_or_core_api_incompatibility(self):
        self.reject(lambda x: x.update({"schema":True}))
        self.reject(lambda x: x.update({"schema":2}))
        self.reject(lambda x: x.update({"core_api":">=2.0,<3.0"}))
        self.reject(lambda x: x.update({"core_api":"*"}))
        self.reject(lambda x: x.update({"kind":"python-import"}))

    def test_rejects_malformed_id_and_slug(self):
        for slug in ("admin","api","power/../core","Power","power.other",""):
            with self.subTest(slug=slug):
                self.reject(lambda x: x.update({"slug":slug}))
        for module_id in ("power","org.Power.Tool","/etc/passwd","org..tool",
                          "org.openasicmanager.power\u0000"):
            with self.subTest(module_id=module_id):
                self.reject(lambda x: x.update({"id":module_id}))

    def test_rejects_cross_module_routing_or_external_upstreams(self):
        for path in ("/api/power","/modules/cameras","/modules/power/../admin",
                     "https://evil.example","/modules/power//abc"):
            with self.subTest(path=path):
                self.reject(lambda x: x["navigation"][0].update({"path":path}))
        for target in ("tcp://127.0.0.1:8080","https://evil.example",
                       "unix:/run/openasicmanager-modules/cameras/http.sock",
                       "unix:/tmp/plugin.sock"):
            with self.subTest(target=target):
                self.reject(lambda x: x["entry"].update({"upstream":target}))
        self.reject(lambda x: x["entry"].update({"route_prefix":"/api"}))

    def test_permissions_are_explicit_and_bounded(self):
        for permission in ("filesystem.root","core.db.read","tuya.tokens.read",
                           "miners.write","*",42):
            with self.subTest(permission=permission):
                self.reject(lambda x: x.update({"permissions":[permission]}))
        self.reject(lambda x: x.update({"permissions":["miners.read","miners.read"]}))
        self.reject(lambda x: x.update({"permissions":"miners.read"}))

    def test_duplicate_navigation_and_unexpected_health(self):
        self.reject(lambda x: x["navigation"].append(x["navigation"][0].copy()))
        self.reject(lambda x: x["health"].update({"path":"/api/execute"}))

    def test_manifest_symlink_and_size_denied(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory)
            actual=base/"module.json"
            actual.write_text(json.dumps(self.power),encoding="utf-8")
            link=base/"symlink.json"
            link.symlink_to(actual)
            with self.assertRaises(InvalidModuleManifest):
                read_manifest(link)
            actual.write_text("x"*16385,encoding="utf-8")
            with self.assertRaises(InvalidModuleManifest):
                read_manifest(actual)

    def test_invalid_json_and_non_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"module.json"
            path.write_text("{",encoding="utf-8")
            with self.assertRaises(InvalidModuleManifest):
                read_manifest(path)
            with self.assertRaises(InvalidModuleManifest):
                read_manifest(Path(directory))


if __name__=="__main__":
    unittest.main()
