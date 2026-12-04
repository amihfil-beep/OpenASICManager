"""Module platform bundle: browser metadata lifecycle and no-runtime regression."""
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
    ModuleRegistryError, init_module_registry, register_disabled,
    update_disabled, list_modules, get_disabled_manifest,
    remove_disabled_by_slug, get_module_navigation,
)

ROOT=Path(__file__).resolve().parents[1]
POWER=json.loads((ROOT/"docs/architecture/examples/power.module.json").read_text(
    encoding="utf-8"
))


class FakeRequest:
    def __init__(self, value=None, *, user="asicadmin",
                 origin="https://asc.alvaruscapital.com",
                 host="asc.alvaruscapital.com", peer="127.0.0.1",
                 content_type="application/json", raw=None):
        self.headers=Headers({
            "content-type":content_type,"host":host,"origin":origin,
            "x-remote-user":user,
        })
        self.client=type("Peer",(),{"host":peer})()
        self.body_value=(
            json.dumps(value,ensure_ascii=False).encode("utf-8")
            if raw is None else raw
        )

    async def body(self):
        return self.body_value


class RegistryBundleTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.database=str(Path(temp.name)/"test.db")
        p=patch("config.DATABASE_PATH",self.database)
        p.start()
        self.addCleanup(p.stop)
        domain=patch("api.modules.app_config.PUBLIC_DOMAIN","asc.alvaruscapital.com")
        domain.start()
        self.addCleanup(domain.stop)
        init_module_registry()
        router=create_module_registry_router()
        self.api={r.path+" "+method:r.endpoint for r in router.routes for method in r.methods}

    def call(self,path,method,request):
        dynamic=path.startswith("/api/modules/metadata/")
        key=("/api/modules/metadata/{slug}" if dynamic else path)+" "+method
        endpoint=self.api[key]
        if dynamic:
            result=(endpoint("power",request) if method in ("GET","DELETE")
                    else asyncio.run(endpoint("power",request)))
        else:
            result=(endpoint(request) if method in ("GET","DELETE")
                    else asyncio.run(endpoint(request)))
        return json.loads(result.body),result.status_code

    def test_create_update_remove_full_lifecycle_without_runtime(self):
        reply,code=self.call("/api/modules/metadata","POST",FakeRequest(POWER))
        self.assertEqual(code,201)
        self.assertFalse(reply["runtime_enabled"])
        self.assertEqual(reply["module"]["state"],"INSTALLED_DISABLED")
        self.assertEqual(get_module_navigation(),[])
        upgraded=copy.deepcopy(POWER)
        upgraded["version"]="0.12.1"
        upgraded["name"]="Обновлённое электропитание"
        item,code=self.call("/api/modules/metadata/power","PUT",FakeRequest(upgraded))
        self.assertEqual(code,200)
        self.assertFalse(item["runtime_enabled"])
        self.assertEqual(list_modules()[0]["version"],"0.12.1")
        self.assertEqual(get_disabled_manifest("power")["name"],upgraded["name"])
        removed,code=self.call("/api/modules/metadata/power","DELETE",FakeRequest())
        self.assertEqual(code,200)
        self.assertFalse(removed["executables_removed"])
        self.assertEqual(list_modules(),[])

    def test_no_downgrades_or_slug_reassignment(self):
        register_disabled(POWER)
        for version in ("0.12.0","0.11.9"):
            proposal=copy.deepcopy(POWER)
            proposal["version"]=version
            with self.subTest(version=version),self.assertRaises(ModuleRegistryError):
                update_disabled(proposal)
        changed=copy.deepcopy(POWER)
        changed["version"]="0.12.1"
        changed["slug"]="replacement"
        changed["entry"]["route_prefix"]="/modules/replacement"
        changed["entry"]["upstream"]="unix:/run/openasicmanager-modules/replacement/http.sock"
        changed["navigation"][0]["path"]="/modules/replacement"
        with self.assertRaisesRegex(ModuleRegistryError,"immutable"):
            update_disabled(changed)

    def test_browser_mutations_require_origin_and_admin(self):
        scenarios=[
            {"user":"engineer"}, {"user":"root"},
            {"origin":"https://evil.example"}, {"origin":""},
            {"host":"evil.example"}, {"peer":"203.0.113.42"},
        ]
        for options in scenarios:
            with self.subTest(options=options),self.assertRaises(HTTPException) as ctx:
                self.call("/api/modules/metadata","POST",FakeRequest(POWER,**options))
            self.assertEqual(ctx.exception.status_code,403)
        self.assertEqual(list_modules(),[])

    def test_metadata_input_restrictions(self):
        for req,status in (
            (FakeRequest(POWER,content_type="text/plain"),415),
            (FakeRequest(raw=b"x"*16385),413),
            (FakeRequest(raw=b"{"),400),
            (FakeRequest(value=["invalid"]),400),
        ):
            with self.subTest(status=status),self.assertRaises(HTTPException) as ctx:
                self.call("/api/modules/metadata","POST",req)
            self.assertEqual(ctx.exception.status_code,status)

    def test_browser_does_not_activate_module_or_grant_scopes(self):
        self.call("/api/modules/metadata","POST",FakeRequest(POWER))
        item,code=self.call("/api/modules/metadata/power","GET",FakeRequest())
        self.assertEqual(code,200)
        self.assertFalse(item["runtime_enabled"])
        self.assertEqual(item["permissions_granted"],[])
        catalog,code=self.call("/api/modules","GET",FakeRequest())
        self.assertEqual(code,200)
        self.assertFalse(catalog["runtime_management_available"])
        self.assertFalse(catalog["actions"]["enable"])
        self.assertFalse(catalog["actions"]["install_package"])
        self.assertFalse(catalog["modules"][0]["enabled"])

    def test_reserved_routes_not_exposed_and_core_preserved(self):
        text=(ROOT/"app/app.py").read_text(encoding="utf-8")
        self.assertIn("create_power_devices_router()",text)
        self.assertIn("create_notifications_router(",text)
        self.assertIn("create_control_router(",text)
        ui=(ROOT/"app/ui/modules.html").read_text(encoding="utf-8")
        self.assertNotIn('fetch("/api/power/control/execute"',ui)
        self.assertNotIn("innerHTML",ui)
        self.assertIn('enable.disabled=true',ui)


if __name__=="__main__":
    unittest.main()
