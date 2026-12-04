"""Module M1 registry acceptance: disabled metadata only, no device control."""
import asyncio
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from starlette.datastructures import Headers

from api.modules import create_module_registry_router
from module_registry.repository import (
    ModuleRegistryError,init_module_registry,try_init_module_registry,safe_list_modules,list_modules,
    register_disabled,remove_disabled,get_module_navigation,
)


POWER=json.loads((
    Path(__file__).resolve().parents[1]/
    "docs/architecture/examples/power.module.json"
).read_text(encoding="utf-8"))


class Request:
    def __init__(self, *, user="asicadmin",
                 origin="https://asc.alvaruscapital.com",
                 peer="127.0.0.1",host="asc.alvaruscapital.com"):
        self.headers=Headers({"x-remote-user":user,"origin":origin,"host":host})
        self.client=type("Peer",(),{"host":peer})()


class ModuleRegistryTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.database=str(Path(temp.name)/"test.db")
        self.config=patch("config.DATABASE_PATH",self.database)
        self.config.start()
        self.addCleanup(self.config.stop)
        init_module_registry()

    def test_empty_registry_does_not_depend_on_any_module(self):
        self.assertEqual(list_modules(),[])
        self.assertEqual(get_module_navigation(),[])

    def test_registration_is_disabled_and_no_routes_activated(self):
        result=register_disabled(POWER)
        self.assertEqual(result["state"],"INSTALLED_DISABLED")
        self.assertEqual(result["id"],"org.openasicmanager.power")
        self.assertEqual(len(list_modules()),1)
        self.assertFalse(list_modules()[0]["enabled"])
        self.assertEqual(get_module_navigation(),[])

    def test_repeated_id_is_rejected_without_overwriting(self):
        register_disabled(POWER)
        with self.assertRaisesRegex(ModuleRegistryError,"already registered"):
            register_disabled(POWER)
        self.assertEqual(len(list_modules()),1)

    def test_duplicate_slug_different_id_rejected(self):
        register_disabled(POWER)
        other=copy.deepcopy(POWER)
        other["id"]="com.example.power"
        with self.assertRaisesRegex(ModuleRegistryError,"slug"):
            register_disabled(other)
        self.assertEqual(len(list_modules()),1)

    def test_uninstall_metadata_only_and_reinstall(self):
        register_disabled(POWER)
        remove_disabled(POWER["id"])
        self.assertEqual(list_modules(),[])
        register_disabled(POWER)
        self.assertEqual(len(list_modules()),1)

    def test_invalid_module_cannot_enter_registry(self):
        invalid=copy.deepcopy(POWER)
        invalid["permissions"].append("filesystem.root")
        with self.assertRaises(ValueError):
            register_disabled(invalid)
        self.assertEqual(list_modules(),[])

    def test_registry_does_not_expose_transport_socket(self):
        register_disabled(POWER)
        dump=json.dumps(list_modules())
        self.assertNotIn("/run/openasicmanager",dump)
        self.assertNotIn("permissions",dump)
        self.assertNotIn("client_secret",dump)

    def test_registry_unique_constraints_survive_restart(self):
        register_disabled(POWER)
        init_module_registry()
        self.assertEqual(len(list_modules()),1)
        with self.assertRaises(ModuleRegistryError):
            register_disabled(POWER)

    def test_module_registry_database_failure_does_not_block_core(self):
        import sqlite3
        with patch("module_registry.repository.init_module_registry",
                   side_effect=sqlite3.OperationalError("locked")):
            self.assertFalse(try_init_module_registry())
        with patch("module_registry.repository.list_modules",
                   side_effect=sqlite3.OperationalError("locked")):
            with self.assertRaisesRegex(ModuleRegistryError,"unavailable"):
                safe_list_modules()

    def test_manager_metadata_lifecycle_requires_admin_boundary(self):
        router=create_module_registry_router()
        paths={r.path for r in router.routes}
        self.assertEqual(paths,{"/modules","/api/modules",
                                "/api/modules/metadata",
                                "/api/modules/metadata/{slug}"})
        self.assertTrue({"GET","POST","PUT","DELETE"}.issubset(
            {m for route in router.routes for m in route.methods}))
        api=next(r.endpoint for r in router.routes if r.path=="/api/modules")
        with patch("api.modules.app_config.PUBLIC_DOMAIN","asc.alvaruscapital.com"):
            reply=api(Request())
            self.assertEqual(reply.status_code,200)
            result=json.loads(reply.body)
            self.assertFalse(result["runtime_management_available"])
            self.assertEqual(result["stage"],"M1_METADATA_LIFECYCLE")
            for changed in (
                {"user":"engineer"},{"user":"root"},{"peer":"203.0.113.1"},
                {"host":"evil.example"}
            ):
                with self.subTest(changed=changed):
                    with self.assertRaises(HTTPException) as ctx:
                        api(Request(**changed))
                    self.assertEqual(ctx.exception.status_code,403)

    def test_original_power_implementation_remains_core_registered(self):
        app_source=(Path(__file__).resolve().parents[1]/"app/app.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("create_power_devices_router()",app_source)
        self.assertIn("create_notifications_router(",app_source)
        self.assertIn("create_control_router(",app_source)


if __name__=="__main__":
    unittest.main()
