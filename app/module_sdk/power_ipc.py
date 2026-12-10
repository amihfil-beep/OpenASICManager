"""Fail-closed, single-attempt Unix IPC for an isolated Power module.

This transport is deliberately NOT wired to the live Tuya worker.
A timeout or disconnected socket is an UNKNOWN result, never a retry signal.
"""
import json
import pwd
import re
import socket
import struct
import uuid
from pathlib import Path


class PowerIPCError(ValueError):
    """No definitive acknowledgement: caller MUST NOT automatically retry."""


SOCKET_PATH = Path("/run/openasicmanager-modules/power/control.sock")
MAX_BYTES = 4096
TIMEOUT = 5.0
CIRCUIT = re.compile(r"1\.(?:[1-9]|[12][0-9]|30)\Z")


def send_power_command(device, action, actor, *, socket_factory=socket.socket,
                       expected_uid=None, request_id=None):
    """Send exactly once; require module Unix UID and correlated response.

    The caller must enforce browser session, Origin, scope, and runtime state.
    The module must independently enforce authorization and durable dedupe.
    """
    if type(device) is not str or CIRCUIT.fullmatch(device) is None:
        raise PowerIPCError("Invalid circuit")
    if type(action) is not str or action not in ("ON", "OFF"):
        raise PowerIPCError("Invalid action")
    if actor != "asicadmin":
        raise PowerIPCError("Operator not authorized")
    try:
        correlation = str(uuid.uuid4()) if request_id is None else str(uuid.UUID(request_id))
        uid = pwd.getpwnam("oam-power").pw_uid if expected_uid is None else expected_uid
        if type(uid) is not int or uid < 1:
            raise PowerIPCError("Invalid service identity")
        payload = json.dumps({
            "version": 1, "request_id": correlation,
            "device": device, "action": action, "actor": actor,
        }, separators=(",", ":"), sort_keys=True).encode("utf-8") + b"\n"
        if len(payload) > MAX_BYTES:
            raise PowerIPCError("Request too large")
        with socket_factory(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(TIMEOUT)
            conn.connect(str(SOCKET_PATH))
            if not hasattr(socket, "SO_PEERCRED"):
                raise PowerIPCError("Peer identity unsupported")
            raw = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
            _, peer_uid, _ = struct.unpack("3i", raw)
            if peer_uid != uid:
                raise PowerIPCError("Unexpected module identity")
            conn.sendall(payload)  # exactly one send; never retry on failure
            reply = bytearray()
            while len(reply) <= MAX_BYTES:
                chunk = conn.recv(min(1024, MAX_BYTES + 1 - len(reply)))
                if not chunk:
                    break
                reply.extend(chunk)
                if b"\n" in chunk:
                    break
        if len(reply) > MAX_BYTES or reply.count(b"\n") != 1 or not reply.endswith(b"\n"):
            raise PowerIPCError("Invalid response framing")
        message = json.loads(reply.decode("utf-8"))
        if (type(message) is not dict
                or set(message) != {"version", "request_id", "decision"}
                or type(message["version"]) is not int or message["version"] != 1
                or message["request_id"] != correlation
                or message["decision"] not in (
                    "REPORTED_TARGET", "ALREADY_SET", "BLOCKED", "UNKNOWN")):
            raise PowerIPCError("Untrusted response")
        return message
    except (OSError, ValueError, UnicodeError, struct.error, TypeError):
        raise PowerIPCError("Power module outcome unknown; manual reconciliation required") from None
