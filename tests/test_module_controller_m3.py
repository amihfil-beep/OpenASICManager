"""Root-controlled demo lifecycle: durable admin consent and recovery."""
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from module_registry.repository import (
    ModuleRegistryError, init_module_registry, list_modules, register_disabled,
)
from module_registry.runtime import (
    init_runtime_store,module_runtime_state,
)
from module_registry.controller import (
    ModuleControllerError, prepare_demo_module,
    activate_demo_module, disable_demo_module,
)


ROOT=Path(__file__).resolve().parents[1]
CAMERAS=json.loads((ROOT/"docs/architecture/examples/cameras.module.json")
                   .read_text(encoding="utf-8"))
POWER=json.loads((ROOT/"docs/architecture/examples/power.module.json")
                 .read_text(encoding="utf-8"))
DIGEST="a"*64


class DemoLifecycleTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        fake=patch("config.DATABASE_PATH",str(Path(temp.name)/"test.sqlite"))
        fake.start()
        self.addCleanup(fake.stop)
        init_module_registry()
        init_runtime_store()
        register_disabled(CAMERAS)
        self.evidence=SimpleNamespace(
            module_id=CAMERAS["id"],slug="cameras",version=CAMERAS["version"],
            package_sha256=DIGEST,publisher="com.example",
        )
        self.admin=patch("module_registry.controller._require_root")
        self.proof=patch("module_registry.controller._verified_archive",
                         return_value=(self.evidence,CAMERAS))
        self.admin.start()
        self.proof.start()
        self.addCleanup(self.admin.stop)
        self.addCleanup(self.proof.stop)

    def prepare(self,**kwargs):
        config=dict(
            slug="cameras",archive="/unused/cameras.zip",signature="/unused/signature",
            granted_scopes=["cameras.read"],admin_actor="asicadmin",
        )
        config.update(kwargs)
        return prepare_demo_module(**config)

    def activate(self):
        return activate_demo_module("cameras","/unused/cameras.zip",
                                    "/unused/signature",health=lambda x:True)

    def test_prepare_does_not_start_a_module(self):
        result=self.prepare()
        self.assertEqual(result["state"],"PREPARED")
        self.assertFalse(list_modules()[0]["enabled"])

    def test_admin_consent_and_cameras_only_gate(self):
        with self.assertRaises(ModuleControllerError):
            self.prepare(admin_actor="engineer")
        with self.assertRaises(ModuleControllerError):
            self.prepare(granted_scopes=["power.circuits.switch"])
        with self.assertRaises(ModuleControllerError):
            self.prepare(granted_scopes=[["cameras.read"]])
        with self.assertRaises(ModuleControllerError):
            prepare_demo_module(
                "power","/unused","/unused",granted_scopes=[],
                admin_actor="asicadmin")
        with self.assertRaises(ModuleControllerError):
            activate_demo_module("power","/unused","/unused")
        self.assertIsNone(module_runtime_state(CAMERAS["id"]))

    def test_successful_start_and_stop_are_durable(self):
        self.prepare()
        with patch("module_registry.controller.start_preprovisioned") as start:
            result=self.activate()
            start.assert_called_once()
        self.assertEqual(result["state"],"ENABLED")
        self.assertTrue(list_modules()[0]["enabled"])
        with patch("module_registry.controller.stop_preprovisioned") as stop:
            result=disable_demo_module("cameras")
            stop.assert_called_once()
        self.assertEqual(result["state"],"DISABLED")
        self.assertFalse(list_modules()[0]["enabled"])

    def test_failed_health_marks_recovery_without_retry(self):
        self.prepare()
        with patch("module_registry.controller.start_preprovisioned",
                   side_effect=RuntimeError("unhealthy")) as start, \
             patch("module_registry.controller.stop_preprovisioned") as stop:
            with self.assertRaisesRegex(ModuleControllerError,"manual check"):
                self.activate()
            start.assert_called_once()
            stop.assert_called_once()
        state=module_runtime_state(CAMERAS["id"])
        self.assertEqual(state["state"],"RECOVERY_REQUIRED")
        self.assertEqual(state["failure_reason"],"HEALTH_FAILED")
        self.assertFalse(list_modules()[0]["enabled"])

    def test_recovery_requires_manual_stop(self):
        self.prepare()
        with patch("module_registry.controller.start_preprovisioned",
                   side_effect=RuntimeError("bad")), \
             patch("module_registry.controller.stop_preprovisioned"):
            with self.assertRaises(ModuleControllerError):
                self.activate()
        with patch("module_registry.controller.stop_preprovisioned") as stop:
            result=disable_demo_module("cameras")
            stop.assert_called_once()
        self.assertEqual(result["state"],"DISABLED")

    def test_no_direct_activation_without_prep(self):
        with patch("module_registry.controller.start_preprovisioned") as start:
            with self.assertRaisesRegex(ModuleControllerError,"not prepared"):
                self.activate()
            start.assert_not_called()


if __name__=="__main__":
    unittest.main()
