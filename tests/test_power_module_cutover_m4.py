"""Power M4 compatibility and cutover security; no physical Tuya commands."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from starlette.datastructures import Headers

from api.power_devices import create_power_devices_router
from module_registry.repository import init_module_registry,register_disabled
from module_registry.runtime import (
    init_runtime_store,prepare_runtime,transition_runtime,
)
from power_devices.module_compat import (
    POWER_READ,POWER_SWITCH,power_access,power_control_ready,power_mode,
)

ROOT=Path(__file__).resolve().parents[1]
POWER=json.loads((
    ROOT/"docs/architecture/examples/power.module.json"
).read_text(encoding="utf-8"))
DOMAIN="asc.alvaruscapital.com"


class Request:
    def __init__(self,body=None,*,user="asicadmin",
                 origin="https://asc.alvaruscapital.com",
                 host=DOMAIN,peer="127.0.0.1"):
        self.headers=Headers({
            "content-type":"application/json","host":host,
            "origin":origin,"x-remote-user":user,
        })
        self.client=type("Peer",(),{"host":peer})()
        self.payload=json.dumps(body).encode("utf-8")

    async def body(self):
        return self.payload


class PowerModuleCutoverTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.database=str(Path(temp.name)/"test.sqlite")
        p=patch("config.DATABASE_PATH",self.database)
        p.start()
        self.addCleanup(p.stop)
        q=patch.multiple(
            "config",
            POWER_DEVICES_ENABLED=True,
            POWER_TUYA_CONTROL_ENABLED=True,
            POWER_MODULE_MODE="legacy",
            POWER_MODULE_DISPATCH_APPROVED=False,
            PUBLIC_DOMAIN=DOMAIN,
        )
        q.start()
        self.addCleanup(q.stop)
        router=create_power_devices_router()
        self.handlers={
            (route.path,method):route.endpoint
            for route in router.routes for method in route.methods
        }

    def toggle(self,mode):
        import config
        config.POWER_MODULE_MODE=mode

    def execute(self,path,body=None,**kwargs):
        handler=self.handlers[(path,"POST")]
        return asyncio.run(handler(Request(
            body or {"device":"1.1","action":"OFF"},**kwargs
        )))

    def provision(self,grants=None,state="ENABLED"):
        init_module_registry()
        init_runtime_store()
        register_disabled(POWER)
        prepare_runtime(
            manifest=POWER,sha256="a"*64,publisher="org.openasicmanager",
            approved_scopes=(
                [POWER_READ,POWER_SWITCH] if grants is None else grants
            ),
            approved_by="asicadmin",
        )
        if state in ("ACTIVATING","ENABLED"):
            transition_runtime(POWER["id"],"PREPARED","ACTIVATING")
        if state=="ENABLED":
            transition_runtime(POWER["id"],"ACTIVATING","ENABLED")

    def test_existing_legacy_still_works_with_empty_registry(self):
        self.assertEqual(power_mode(),"legacy")
        self.assertTrue(power_access(POWER_READ))
        self.assertTrue(power_control_ready())
        with patch("api.power_devices.request_tuya_switch",
                   return_value={"decision":"REPORTED_TARGET"}) as sender:
            reply=self.execute("/api/power/control/execute")
        self.assertEqual(reply.status_code,200)
        sender.assert_called_once_with(device="1.1",action="OFF",actor="asicadmin")

    def test_legacy_power_page_keeps_legacy_api_paths(self):
        page=self.handlers[("/power","GET")]()
        self.assertEqual(page.status_code,200)
        self.assertIn(b"/api/power/devices",page.body)
        self.assertIn(b"/api/power/control/execute",page.body)
        self.assertNotIn(b"/api/modules/power/control/execute",page.body)

    def test_module_routes_do_not_exist_functionally_in_legacy(self):
        with self.assertRaises(HTTPException) as ctx:
            self.handlers[("/modules/power","GET")]()
        self.assertEqual(ctx.exception.status_code,404)
        with patch("api.power_devices.request_tuya_switch") as sender:
            with self.assertRaises(HTTPException) as ctx:
                self.execute("/api/modules/power/control/execute")
            self.assertEqual(ctx.exception.status_code,404)
            sender.assert_not_called()

    def test_unregistered_module_denies_everything_without_legacy_fallback(self):
        self.toggle("module")
        self.assertFalse(power_access(POWER_READ))
        self.assertFalse(power_control_ready())
        with patch("api.power_devices.request_tuya_switch") as sender:
            with self.assertRaises(HTTPException) as ctx:
                self.execute("/api/power/control/execute")
            self.assertEqual(ctx.exception.status_code,404)
            sender.assert_not_called()

    def test_prepared_or_pending_module_is_not_active(self):
        self.toggle("module")
        self.provision(state="ACTIVATING")
        self.assertFalse(power_access(POWER_READ))
        self.assertFalse(power_access(POWER_SWITCH))

    def test_module_can_be_read_only(self):
        self.toggle("module")
        self.provision(grants=[POWER_READ])
        self.assertTrue(power_access(POWER_READ))
        self.assertFalse(power_access(POWER_SWITCH))
        self.assertFalse(power_control_ready())
        page=self.handlers[("/modules/power","GET")]()
        self.assertEqual(page.status_code,200)
        self.assertIn(b"/api/modules/power/devices",page.body)
        self.assertIn(b"/api/modules/power/control/execute",page.body)
        self.assertNotIn(b'fetch("/api/power/control/execute"',page.body)
        with patch("api.power_devices.request_tuya_switch") as sender:
            with self.assertRaises(HTTPException) as ctx:
                self.execute("/api/modules/power/control/execute")
            self.assertEqual(ctx.exception.status_code,503)
            sender.assert_not_called()

    def test_dispatch_needs_separate_approval_after_enabled(self):
        self.toggle("module")
        self.provision()
        self.assertTrue(power_access(POWER_SWITCH))
        self.assertFalse(power_control_ready())
        with patch("api.power_devices.request_tuya_switch") as sender:
            with self.assertRaises(HTTPException) as ctx:
                self.execute("/api/modules/power/control/execute")
            self.assertEqual(ctx.exception.status_code,503)
            sender.assert_not_called()

    def test_approved_module_uses_same_single_worker_call(self):
        import config
        self.toggle("module")
        self.provision()
        config.POWER_MODULE_DISPATCH_APPROVED=True
        with patch("power_devices.module_compat.module_service_ready",
                   return_value=True), \
             patch("api.power_devices.request_tuya_switch",
                   return_value={"decision":"REPORTED_TARGET"}) as sender:
            result=self.execute("/api/modules/power/control/execute")
        self.assertEqual(result.status_code,200)
        sender.assert_called_once_with(device="1.1",action="OFF",actor="asicadmin")

    def test_enabled_module_with_dispatch_approval_still_requires_live_service(self):
        import config
        self.toggle("module")
        self.provision()
        config.POWER_MODULE_DISPATCH_APPROVED=True
        with patch("power_devices.module_compat.module_service_ready",
                   return_value=False), \
             patch("api.power_devices.request_tuya_switch") as sender:
            with self.assertRaises(HTTPException) as ctx:
                self.execute("/api/modules/power/control/execute")
            self.assertEqual(ctx.exception.status_code,503)
            sender.assert_not_called()

    def test_runtime_service_gate_requires_both_sandbox_and_health(self):
        from types import SimpleNamespace
        from power_devices.module_compat import module_service_ready
        for snapshot,health,expected in (
            (SimpleNamespace(runtime_eligible=True,active=True),True,True),
            (SimpleNamespace(runtime_eligible=True,active=False),True,False),
            (SimpleNamespace(runtime_eligible=False,active=True),True,False),
            (SimpleNamespace(runtime_eligible=True,active=True),False,False),
        ):
            with self.subTest(snapshot=snapshot,health=health), \
                 patch("power_devices.module_compat.inspect_service",
                       return_value=snapshot), \
                 patch("power_devices.module_compat.probe_module_health",
                       return_value=health):
                self.assertEqual(module_service_ready(),expected)

    def test_untrusted_operator_cannot_dispatch_after_approval(self):
        import config
        self.toggle("module")
        self.provision()
        config.POWER_MODULE_DISPATCH_APPROVED=True
        for changes in (
            {"user":"engineer"},
            {"origin":"https://evil.example"},
            {"peer":"203.0.113.17"},
            {"host":"evil.example"},
        ):
            with self.subTest(changes=changes):
                with patch("power_devices.module_compat.module_service_ready",
                           return_value=True), \
                     patch("api.power_devices.request_tuya_switch") as sender:
                    with self.assertRaises(HTTPException) as ctx:
                        self.execute("/api/modules/power/control/execute",
                                     **changes)
                    self.assertEqual(ctx.exception.status_code,403)
                    sender.assert_not_called()

    def test_off_and_invalid_mode_never_use_worker(self):
        for mode in ("off","unrecognized","MODULE",""):
            with self.subTest(mode=mode):
                self.toggle(mode)
                self.assertFalse(power_access(POWER_READ))
                self.assertFalse(power_control_ready())

    def test_core_does_not_depend_on_power_module(self):
        source=(ROOT/"app/app.py").read_text(encoding="utf-8")
        self.assertIn("create_control_router(",source)
        self.assertIn("create_notifications_router(",source)
        self.assertIn("create_power_devices_router()",source)


if __name__=="__main__":
    unittest.main()
