"""Isolated Power IPC request handler (NO hardware dispatcher).

Callers are authenticated by kernel SO_PEERCRED and a pinned Core UID.
All accepted requests are durably journaled. This implementation deliberately
returns BLOCKED for new requests: real Tuya actuation remains out of scope.
"""
import json
import socket
import struct

from module_sdk.power_storage.repository import PowerJournal, PowerLedgerError, validate_request


MAX_MESSAGE = 4096
MAX_REPLY = 4096
TIMEOUT = 5.0


class PowerServerError(ValueError):
    """Invalid or untrusted IPC connection."""


def response(request_id, decision):
    return {"version": 1, "request_id": request_id, "decision": decision}


def serve_connection(conn, *, journal, expected_core_uid):
    """Handle a single connection and one bounded request, without retry."""
    if type(expected_core_uid) is not int or expected_core_uid < 1:
        raise PowerServerError("Invalid Core service UID")
    conn.settimeout(TIMEOUT)
    if not hasattr(socket, "SO_PEERCRED"):
        raise PowerServerError("Kernel peer authentication unavailable")
    raw = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
    _, peer_uid, _ = struct.unpack("3i", raw)
    if peer_uid != expected_core_uid:
        raise PowerServerError("Unauthorized Core peer")
    wire = bytearray()
    while len(wire) <= MAX_MESSAGE:
        part = conn.recv(min(1024, MAX_MESSAGE + 1 - len(wire)))
        if not part:
            break
        wire.extend(part)
        if b"\n" in wire:
            break
    if len(wire) > MAX_MESSAGE or wire.count(b"\n") != 1 or not wire.endswith(b"\n"):
        raise PowerServerError("Invalid message boundary")
    try:
        request = validate_request(json.loads(wire[:-1].decode("utf-8")))
    except (ValueError, UnicodeError, TypeError) as exc:
        raise PowerServerError("Invalid power command") from exc

    is_new, prior = journal.reserve(request)
    if is_new:
        # Actuator integration must NOT happen here without independent approval.
        # Record explicit refusal; this mock-safe server cannot switch circuits.
        journal.complete(request["request_id"], "BLOCKED")
        decision = "BLOCKED"
    else:
        decision = prior
    outgoing = json.dumps(
        response(request["request_id"], decision),
        separators=(",", ":"), sort_keys=True,
    ).encode("ascii") + b"\n"
    if len(outgoing) > MAX_REPLY:
        raise PowerServerError("Oversized response")
    conn.sendall(outgoing)
    return decision
