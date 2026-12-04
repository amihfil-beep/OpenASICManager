"""Independent demo module transport: no external camera/device integration."""
import importlib.util
import os
from pathlib import Path
import socket
import threading
import unittest

from module_sdk.health_transport import HEADERS

ROOT=Path(__file__).resolve().parents[1]
DEMO=ROOT/"examples/modules/cameras_demo/service.py"
UNIT=ROOT/"examples/modules/cameras_demo/openasicmanager-module-cameras.service"
spec=importlib.util.spec_from_file_location("cameras_demo",DEMO)
demo=importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)


class DemoModuleTests(unittest.TestCase):
    def exchange(self,body,*,allowed=True):
        client,server=socket.socketpair(socket.AF_UNIX,socket.SOCK_STREAM)
        errors=[]
        def serve():
            try:
                with server:
                    demo.serve_one(server,trusted_uid=os.geteuid()+(0 if allowed else 1))
            except Exception as exc:
                errors.append(str(exc))
        thread=threading.Thread(target=serve,daemon=True)
        thread.start()
        try:
            with client:
                client.settimeout(4)
                try:
                    client.sendall(body)
                except BrokenPipeError:
                    if allowed:
                        raise
                    response=b""
                    return response
                response=b""
                while True:
                    part=client.recv(4096)
                    if not part:break
                    response+=part
        finally:
            thread.join(timeout=3)
        self.assertFalse(errors,errors)
        return response

    def test_independent_health_protocol(self):
        reply=self.exchange(HEADERS)
        self.assertIn(b"HTTP/1.1 200 OK",reply)
        self.assertIn(b'"module_id":"cameras"',reply)
        self.assertIn(b'"healthy":true',reply)

    def test_no_device_or_control_endpoint(self):
        for request in (
            b"POST /internal/health HTTP/1.1\r\nHost: localhost\r\n\r\n",
            b"GET /api/cameras/control HTTP/1.1\r\nHost: localhost\r\n\r\n",
            b"GET /internal/health HTTP/1.1\r\nHost: evil\r\n\r\n",
        ):
            with self.subTest(request=request[:40]):
                self.assertEqual(self.exchange(request),b"")

    def test_wrong_unix_peer_is_refused(self):
        self.assertEqual(self.exchange(HEADERS,allowed=False),b"")

    def test_static_sandbox_unit_has_exact_identity(self):
        text=UNIT.read_text(encoding="utf-8")
        for marker in (
            "User=oam-cameras","Group=oam-cameras",
            "NoNewPrivileges=yes","ProtectSystem=strict",
            "ProtectHome=yes","PrivateTmp=yes",
            "RestrictAddressFamilies=AF_UNIX",
            "IPAddressDeny=any",
        ):
            self.assertIn(marker,text)
        self.assertNotIn("[Install]",text)
        self.assertNotIn("openasicmanager-tuya-control",text)

    def test_module_source_does_not_import_core_or_tuya(self):
        text=DEMO.read_text(encoding="utf-8")
        for name in ("from db import","from config import","power_devices",
                     "TuyaSingleCommandHTTPS","requests.post"):
            self.assertNotIn(name,text)


if __name__=="__main__":
    unittest.main()
