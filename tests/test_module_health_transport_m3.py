"""Local Unix module health: authenticated peer, strict bounded read-only GET."""
import json
import os
import socket
import struct
import threading
import unittest

from module_sdk.health_transport import (
    ModuleHealthError, HEADERS, probe_module_health,
)


class HealthTests(unittest.TestCase):
    def exchange(self, reply, *, wrong_uid=False):
        client,server=socket.socketpair(socket.AF_UNIX,socket.SOCK_STREAM)
        errors=[]
        class Proxy:
            def __enter__(self): return self
            def __exit__(self,*args): client.close()
            def settimeout(self,val): client.settimeout(val)
            def connect(self,path):
                if path!="/run/openasicmanager-modules/cameras/http.sock":
                    raise AssertionError("Wrong service path")
            def getsockopt(self,*args): return client.getsockopt(*args)
            def sendall(self,value): client.sendall(value)
            def recv(self,n): return client.recv(n)
        def worker():
            try:
                with server:
                    request=server.recv(8192)
                    if request!=HEADERS:
                        errors.append("Unexpected request")
                    server.sendall(reply)
            except Exception as exc:
                errors.append(str(exc))
        thread=threading.Thread(target=worker,daemon=True)
        thread.start()
        try:
            result=probe_module_health(
                "cameras",socket_factory=lambda *a:Proxy(),
                expected_uid=os.geteuid()+(1 if wrong_uid else 0))
        finally:
            thread.join(timeout=3)
        self.assertFalse(errors,errors)
        return result

    @staticmethod
    def response(data,*,code=b"HTTP/1.1 200 OK",content_type=b"application/json"):
        body=json.dumps(data).encode("utf-8")
        return (code+b"\r\nContent-Type: "+content_type+
                b"\r\nContent-Length: "+str(len(body)).encode()+
                b"\r\n\r\n"+body)

    def test_strict_health_success(self):
        self.assertTrue(self.exchange(self.response({
            "module_id":"cameras","healthy":True})))

    def test_wrong_unix_peer_rejected(self):
        with self.assertRaises(ModuleHealthError):
            self.exchange(self.response({
                "module_id":"cameras","healthy":True}),wrong_uid=True)

    def test_wrong_module_or_unhealthy_rejected(self):
        for data in (
            {"module_id":"power","healthy":True},
            {"module_id":"cameras","healthy":False},
            {"module_id":"cameras","healthy":1},
            {"module_id":"cameras","healthy":True,"private_secret":"no"},
        ):
            with self.subTest(data=data),self.assertRaises(ModuleHealthError):
                self.exchange(self.response(data))

    def test_rejects_malformed_http_headers_and_response(self):
        for reply in (
            b"HTTP/1.1 200 OK\r\n\r\n{}",
            self.response({"module_id":"cameras","healthy":True},
                          content_type=b"text/html"),
            self.response({"module_id":"cameras","healthy":True},
                          code=b"HTTP/1.1 500 Error"),
            self.response({"module_id":"cameras","healthy":True})+b"EXTRA",
            b"x"*9000,
        ):
            with self.subTest(reply=reply[:60]),self.assertRaises(ModuleHealthError):
                self.exchange(reply)

    def test_no_arbitrary_socket_path(self):
        for slug in ("../power","Power","power/../../../admin",""):
            with self.subTest(slug=slug),self.assertRaises(ModuleHealthError):
                probe_module_health(slug,expected_uid=os.geteuid())


if __name__=="__main__":
    unittest.main()
