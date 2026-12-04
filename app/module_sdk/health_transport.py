"""Bounded read-only health probe over module-owned Unix socket.

Only the dedicated module Unix account may serve the socket. Peer identity
is verified using kernel SO_PEERCRED, not a browser-supplied header.
No control action or manufacturer network request is performed.
"""
import json
import os
import pwd
import re
import socket
import stat
import struct
from pathlib import Path

from module_sdk.manifest import SLUG_RE


class ModuleHealthError(ValueError):
    """Health check failure; details are sanitized for untrusted modules."""


MAX_RESPONSE = 8192
SOCKET_TIMEOUT = 3.0
HEADERS = b"GET /internal/health HTTP/1.1\r\nHost: localhost\r\nAccept: application/json\r\nConnection: close\r\n\r\n"


def probe_module_health(slug, *, socket_factory=socket.socket,
                        expected_uid=None):
    """Return True only for healthy, identity-matched isolated module."""
    if (type(slug) is not str or len(slug) > 48
            or SLUG_RE.fullmatch(slug) is None):
        raise ModuleHealthError("Invalid module slug")
    path = Path("/run/openasicmanager-modules") / slug / "http.sock"
    try:
        uid = (pwd.getpwnam("oam-" + slug).pw_uid
               if expected_uid is None else expected_uid)
        if type(uid) is not int or uid < 1:
            raise ModuleHealthError("Invalid module service owner")
        conn = socket_factory(socket.AF_UNIX, socket.SOCK_STREAM)
        with conn:
            conn.settimeout(SOCKET_TIMEOUT)
            conn.connect(str(path))
            if not hasattr(socket, "SO_PEERCRED"):
                raise ModuleHealthError("Peer credentials unavailable")
            raw = conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12)
            _,peer_uid,_ = struct.unpack("3i",raw)
            if peer_uid != uid:
                raise ModuleHealthError("Wrong module service identity")
            conn.sendall(HEADERS)
            chunks = bytearray()
            while len(chunks) <= MAX_RESPONSE:
                item = conn.recv(MAX_RESPONSE + 1 - len(chunks))
                if not item:
                    break
                chunks.extend(item)
            if len(chunks) > MAX_RESPONSE:
                raise ModuleHealthError("Oversized module health reply")
        headers,separator,body=bytes(chunks).partition(b"\r\n\r\n")
        if not separator or b"\r\n" not in headers:
            raise ModuleHealthError("Malformed module health HTTP")
        lines=headers.split(b"\r\n")
        if lines[0] != b"HTTP/1.1 200 OK":
            raise ModuleHealthError("Module health not ready")
        parsed = {}
        for header in lines[1:]:
            name,delimiter,value=header.partition(b":")
            if not delimiter:
                raise ModuleHealthError("Malformed health headers")
            name=name.strip().lower()
            if name in parsed:
                raise ModuleHealthError("Duplicate health header")
            parsed[name]=value.strip().lower()
        if parsed.get(b"content-type",b"").split(b";",1)[0] != b"application/json":
            raise ModuleHealthError("Invalid module health content type")
        if b"transfer-encoding" in parsed:
            raise ModuleHealthError("Unsupported module health framing")
        if b"content-length" in parsed:
            declared=parsed[b"content-length"]
            if not declared.isdigit() or int(declared)!=len(body):
                raise ModuleHealthError("Module health framing mismatch")
        if len(body)>4096:
            raise ModuleHealthError("Module health body too large")
        try:
            result=json.loads(body.decode("utf-8"))
        except (ValueError,UnicodeError):
            raise ModuleHealthError("Invalid module health JSON") from None
        if (type(result) is not dict or set(result)!={"module_id","healthy"}
                or result["module_id"]!=slug
                or result["healthy"] is not True):
            raise ModuleHealthError("Module health identity or state mismatch")
        return True
    except (OSError,ValueError,struct.error):
        raise ModuleHealthError("Module health unavailable") from None
