"""Power preview -> Unix worker denial integration, entirely local and safe."""
import asyncio
import json
import os
import socket
import threading
import unittest
from unittest.mock import patch

from starlette.datastructures import Headers
from api.power_devices import create_power_devices_router
from power_devices.ipc_client import power_worker_deny_probe
from power_devices.worker_unix_deny import deny_request


PROPOSAL = {
    "device": "1.1",
    "action": "OFF",
    "confirmation": "ОТКЛЮЧИТЬ ПИТАНИЕ 1.1",
}


class BrowserRequest:
    def __init__(self, *, origin="https://asc.alvaruscapital.com",
                 user="asicadmin"):
        self.headers = Headers({
            "content-type": "application/json",
            "host": "asc.alvaruscapital.com",
            "origin": origin,
            "x-remote-user": user,
        })
        self.client = type("Peer", (), {"host": "127.0.0.1"})()

    async def body(self):
        return json.dumps(PROPOSAL, ensure_ascii=False).encode("utf-8")


class PowerWorkerPreviewIPCTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        router = create_power_devices_router()
        cls.endpoint = staticmethod(next(
            route.endpoint for route in router.routes
            if route.path == "/api/power/control/preview"
        ))

    def api_request(self, **kwargs):
        return asyncio.run(self.endpoint(BrowserRequest(**kwargs)))

    def test_feature_flag_off_never_probes_worker(self):
        with patch("api.power_devices.app_config.POWER_DEVICES_ENABLED", True), \
             patch("api.power_devices.app_config.PUBLIC_DOMAIN",
                   "asc.alvaruscapital.com"), \
             patch("api.power_devices.app_config.POWER_WORKER_DENY_PROBE_ENABLED",
                   False), \
             patch("api.power_devices.power_worker_deny_probe") as probe:
            reply = self.api_request()
            self.assertEqual(reply.status_code, 423)
            self.assertEqual(json.loads(reply.body)["worker_status"], "NOT_CHECKED")
            probe.assert_not_called()

    def test_enabled_flag_diagnostic_only_still_denies(self):
        with patch("api.power_devices.app_config.POWER_DEVICES_ENABLED", True), \
             patch("api.power_devices.app_config.PUBLIC_DOMAIN",
                   "asc.alvaruscapital.com"), \
             patch("api.power_devices.app_config.POWER_WORKER_DENY_PROBE_ENABLED",
                   True), \
             patch("api.power_devices.power_worker_deny_probe",
                   return_value="WORKER_DENIED") as probe:
            reply = self.api_request()
            value = json.loads(reply.body)
            self.assertEqual(reply.status_code, 423)
            self.assertEqual(value["worker_status"], "WORKER_DENIED")
            self.assertEqual(value["decision"], "BLOCKED")
            self.assertFalse(value["control_enabled"])
            self.assertFalse(value["electrical_command_sent"])
            probe.assert_called_once_with(PROPOSAL)

    def test_untrusted_browser_identity_or_origin_not_forwarded(self):
        for overrides in ({"user": "root"}, {"origin": "https://evil.example"}):
            with self.subTest(overrides=overrides), \
                 patch("api.power_devices.app_config.POWER_DEVICES_ENABLED", True), \
                 patch("api.power_devices.app_config.PUBLIC_DOMAIN",
                       "asc.alvaruscapital.com"), \
                 patch("api.power_devices.app_config.POWER_WORKER_DENY_PROBE_ENABLED",
                       True), \
                 patch("api.power_devices.power_worker_deny_probe") as probe:
                reply = self.api_request(**overrides)
                self.assertEqual(reply.status_code, 423)
                self.assertEqual(
                    json.loads(reply.body)["worker_status"], "NOT_CHECKED"
                )
                probe.assert_not_called()

    def test_real_unix_socketpair_to_worker_is_still_denied(self):
        client, server = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        errors = []

        def serve():
            try:
                with server:
                    response = deny_request(server, expected_uid=os.getuid())
                    server.sendall(response)
            except Exception as exc:
                errors.append(type(exc).__name__)

        worker = threading.Thread(target=serve)
        worker.start()

        def socket_factory(family, kind):
            self.assertEqual(family, socket.AF_UNIX)
            self.assertEqual(kind, socket.SOCK_STREAM)
            class SocketProxy:
                def settimeout(self, value):
                    client.settimeout(value)
                def connect(self, address):
                    self_address = "/run/openasicmanager-power/control.sock"
                    if address != self_address:
                        raise AssertionError("Unexpected address")
                def sendall(self, value):
                    client.sendall(value)
                def recv(self, count):
                    return client.recv(count)
                def close(self):
                    client.close()
            return SocketProxy()

        result = power_worker_deny_probe(PROPOSAL, connector=socket_factory)
        worker.join(timeout=3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(result, "WORKER_DENIED")

    def test_unavailable_socket_fails_closed(self):
        class DownSocket:
            def settimeout(self, value):
                pass
            def connect(self, path):
                raise FileNotFoundError("socket not installed")
            def close(self):
                pass

        result = power_worker_deny_probe(
            PROPOSAL, connector=lambda *args: DownSocket(),
        )
        self.assertEqual(result, "WORKER_UNAVAILABLE")

    def test_unexpected_worker_reply_is_not_trusted(self):
        class ResponseSocket:
            def settimeout(self, value):
                pass
            def connect(self, path):
                pass
            def sendall(self, data):
                pass
            def recv(self, count):
                return b'{"decision":"ALLOWED","electrical_command_sent":true}\n'
            def close(self):
                pass
        result = power_worker_deny_probe(
            PROPOSAL, connector=lambda *args: ResponseSocket(),
        )
        self.assertEqual(result, "WORKER_UNTRUSTED_RESPONSE")


if __name__ == "__main__":
    unittest.main()
