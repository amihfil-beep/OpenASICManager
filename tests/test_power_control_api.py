"""Security regression for actual Tuya power-control API, no real electricity."""
import asyncio
import json
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from starlette.datastructures import Headers
from api.power_devices import create_power_devices_router

DOMAIN="asc.alvaruscapital.com"


class FakeRequest:
    def __init__(self, value=None, *, user="asicadmin",
                 origin="https://asc.alvaruscapital.com",
                 host=DOMAIN, peer="127.0.0.1",
                 content_type="application/json", raw=None):
        self.payload=(json.dumps(value).encode("utf-8") if raw is None else raw)
        self.headers=Headers({
            "content-type":content_type, "host":host,
            "origin":origin, "x-remote-user":user,
        })
        self.client=type("Peer",(),{"host":peer})()

    async def body(self):
        return self.payload


class PowerExecutionAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        router=create_power_devices_router()
        cls.paths={r.path for r in router.routes}
        cls.endpoint=staticmethod(next(
            route.endpoint for route in router.routes
            if route.path=="/api/power/control/execute"
        ))

    def call(self,request):
        with patch("api.power_devices.app_config.POWER_DEVICES_ENABLED",True), \
             patch("api.power_devices.app_config.POWER_TUYA_CONTROL_ENABLED",True), \
             patch("api.power_devices.app_config.PUBLIC_DOMAIN",DOMAIN), \
             patch("api.power_devices.request_tuya_switch",
                   return_value={"decision":"REPORTED_TARGET","relay_reported":"OFF"}) as sender:
            result=asyncio.run(self.endpoint(request))
        return result,sender

    def test_deprecated_routes_are_gone(self):
        self.assertNotIn("/api/power/control/preview",self.paths)
        self.assertNotIn("/api/power/control/verify-operator",self.paths)

    def test_valid_operator_switches_exactly_one_circuit(self):
        response,sender=self.call(FakeRequest({"device":"1.30","action":"OFF"}))
        self.assertEqual(response.status_code,200)
        sender.assert_called_once_with(device="1.30",action="OFF",actor="asicadmin")

    def test_spoofed_identity_origin_or_untrusted_proxy_denied(self):
        scenarios=[
            {"user":"engineer"}, {"user":"root"},
            {"user":"asicadmin,root"}, {"origin":"https://evil.example"},
            {"origin":""}, {"host":"evil.example"},
            {"peer":"203.0.113.8"},
        ]
        for options in scenarios:
            with self.subTest(options=options):
                with self.assertRaises(HTTPException) as ctx:
                    self.call(FakeRequest({"device":"1.1","action":"OFF"},**options))
                self.assertEqual(ctx.exception.status_code,403)

    def test_rejects_bad_device_action_or_arbitrary_metadata(self):
        for body in (
            {"device":"1.0","action":"OFF"},
            {"device":"1.31","action":"ON"},
            {"device":"1.01","action":"OFF"},
            {"device":"1.1","action":"REBOOT"},
            {"device":"1.1","action":"OFF","device_id":"foreign"},
            {"device":["1.1","1.2"],"action":"OFF"},
        ):
            with self.subTest(body=body),self.assertRaises(HTTPException) as ctx:
                self.call(FakeRequest(body))
            self.assertEqual(ctx.exception.status_code,400)

    def test_rejects_non_json_and_oversized_messages(self):
        with self.assertRaises(HTTPException) as ctx:
            self.call(FakeRequest({"device":"1.1","action":"OFF"},content_type="text/plain"))
        self.assertEqual(ctx.exception.status_code,415)
        with self.assertRaises(HTTPException) as ctx:
            self.call(FakeRequest(raw=b"x"*513))
        self.assertEqual(ctx.exception.status_code,413)

    def test_endpoint_default_disabled(self):
        request=FakeRequest({"device":"1.1","action":"OFF"})
        with patch("api.power_devices.app_config.POWER_DEVICES_ENABLED",True), \
             patch("api.power_devices.app_config.POWER_TUYA_CONTROL_ENABLED",False):
            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(self.endpoint(request))
        self.assertEqual(ctx.exception.status_code,503)

    def test_uncertain_worker_reply_does_not_claim_success(self):
        with patch("api.power_devices.app_config.POWER_DEVICES_ENABLED",True), \
             patch("api.power_devices.app_config.POWER_TUYA_CONTROL_ENABLED",True), \
             patch("api.power_devices.app_config.PUBLIC_DOMAIN",DOMAIN), \
             patch("api.power_devices.request_tuya_switch",
                   return_value={"decision":"UNKNOWN","reason":"WORKER_UNAVAILABLE"}):
            result=asyncio.run(self.endpoint(
                FakeRequest({"device":"1.1","action":"OFF"})
            ))
        self.assertEqual(result.status_code,502)


if __name__=="__main__":
    unittest.main()
