"""Durable module activation state and safe registry coordination."""
import copy
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from module_registry.repository import (
    ModuleRegistryError, init_module_registry, list_modules,
    register_disabled, update_disabled, remove_disabled_by_slug,
)
from module_registry.runtime import (
    ModuleLifecycleError, init_runtime_store, prepare_runtime,
    module_runtime_state, transition_runtime, discard_disabled_runtime,
)

ROOT=Path(__file__).resolve().parents[1]
POWER=json.loads((
    ROOT/"docs/architecture/examples/power.module.json"
).read_text(encoding="utf-8"))


class RuntimeLedgerTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher=patch("config.DATABASE_PATH",str(Path(temp.name)/"test.sqlite"))
        patcher.start()
        self.addCleanup(patcher.stop)
        init_module_registry()
        init_runtime_store()
        register_disabled(POWER)

    def prepare(self,**params):
        defaults=dict(
            manifest=POWER,sha256="a"*64,publisher="org.openasicmanager",
            approved_scopes=["miners.read","power.circuits.read"],
            approved_by="asicadmin",
        )
        defaults.update(params)
        return prepare_runtime(**defaults)

    def test_signed_metadata_starts_prepared_not_enabled(self):
        result=self.prepare()
        self.assertEqual(result["state"],"PREPARED")
        self.assertFalse(result["enabled"])
        state=module_runtime_state(POWER["id"])
        self.assertEqual(state["state"],"PREPARED")
        self.assertEqual(state["granted_scopes"],
                         ["miners.read","power.circuits.read"])
        self.assertFalse(list_modules()[0]["enabled"])

    def test_exact_manifest_provenance(self):
        changed=copy.deepcopy(POWER)
        changed["name"]="Different"
        with self.assertRaisesRegex(ModuleLifecycleError,"differs"):
            self.prepare(manifest=changed)
        self.assertIsNone(module_runtime_state(POWER["id"]))

    def test_only_declared_grants_are_allowed(self):
        with self.assertRaisesRegex(ModuleLifecycleError,"Undeclared"):
            self.prepare(approved_scopes=["core.root"])
        with self.assertRaisesRegex(ModuleLifecycleError,"Administrator"):
            self.prepare(approved_by="operator")
        with self.assertRaisesRegex(ModuleLifecycleError,"digest"):
            self.prepare(sha256="../bad")
        self.assertIsNone(module_runtime_state(POWER["id"]))

    def test_activation_cas_is_durable_and_not_automatically_retried(self):
        self.prepare()
        identifier=POWER["id"]
        self.assertEqual(
            transition_runtime(identifier,"PREPARED","ACTIVATING")["state"],
            "ACTIVATING",
        )
        self.assertFalse(list_modules()[0]["enabled"])
        self.assertEqual(module_runtime_state(identifier)["state"],"ACTIVATING")
        with self.assertRaisesRegex(ModuleLifecycleError,"Concurrent"):
            transition_runtime(identifier,"PREPARED","ACTIVATING")
        transition_runtime(identifier,"ACTIVATING","ENABLED")
        self.assertTrue(list_modules()[0]["enabled"])

    def test_unsafe_registry_edit_and_delete_blocked_during_activation(self):
        self.prepare()
        updated=copy.deepcopy(POWER)
        updated["version"]="0.12.1"
        with self.assertRaises(ModuleRegistryError):
            update_disabled(updated)
        with self.assertRaises(sqlite3.IntegrityError):
            remove_disabled_by_slug("power")
        self.assertEqual(list_modules()[0]["version"],"0.12.0")

    def test_failure_requires_manual_recovery(self):
        self.prepare()
        identifier=POWER["id"]
        transition_runtime(identifier,"PREPARED","ACTIVATING")
        transition_runtime(
            identifier,"ACTIVATING","RECOVERY_REQUIRED",
            failure_reason="HEALTH_FAILED",
        )
        self.assertFalse(list_modules()[0]["enabled"])
        with self.assertRaises(ModuleLifecycleError):
            transition_runtime(identifier,"RECOVERY_REQUIRED","ENABLED")
        transition_runtime(identifier,"RECOVERY_REQUIRED","DISABLING")
        transition_runtime(identifier,"DISABLING","DISABLED")
        discard_disabled_runtime(identifier)
        remove_disabled_by_slug("power")
        self.assertEqual(list_modules(),[])

    def test_double_prepare_or_revoke_active_grants_denied(self):
        self.prepare()
        with self.assertRaises(ModuleLifecycleError):
            self.prepare()
        identifier=POWER["id"]
        transition_runtime(identifier,"PREPARED","ACTIVATING")
        transition_runtime(identifier,"ACTIVATING","ENABLED")
        with self.assertRaises(ModuleLifecycleError):
            discard_disabled_runtime(identifier)

    def test_registered_core_keeps_asic_and_telegram_no_runtime_dependency(self):
        source=(ROOT/"app/app.py").read_text(encoding="utf-8")
        self.assertIn("create_notifications_router(",source)
        self.assertIn("create_control_router(",source)
        self.assertIn("try_init_runtime_store()",source)


if __name__=="__main__":
    unittest.main()
