"""Bounded diagnostic client for the DENY-ONLY local Power Worker.

No Tuya transport, privileged execution or authorization capability.
Use is opt-in. Any IPC failure must be handled as BLOCKED, never as success.
"""
import json
import socket

from power_devices.worker_unix_deny import SOCKET_PATH


MAX_REPLY_BYTES = 2048
TIMEOUT_SECONDS = 1.5


def power_worker_deny_probe(proposal, *, connector=None):
    """Ask the separate worker to reject exactly one validated proposal.

    Fail closed on missing worker, timeouts, truncated or malformed replies.
    The return value deliberately contains no 'approved' or dispatch flag.
    """
    if type(proposal) is not dict or set(proposal) != {
        "device", "action", "confirmation"
    }:
        return "INVALID_PROPOSAL"
    if (type(proposal["device"]) is not str
            or type(proposal["action"]) is not str
            or type(proposal["confirmation"]) is not str):
        return "INVALID_PROPOSAL"
    payload = (json.dumps(
        proposal, ensure_ascii=False, separators=(",", ":"),
    ) + "\n").encode("utf-8")
    if len(payload) > 2048:
        return "INVALID_PROPOSAL"
    if connector is None:
        connector = socket.socket
    connection = None
    try:
        connection = connector(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.settimeout(TIMEOUT_SECONDS)
        connection.connect(SOCKET_PATH)
        connection.sendall(payload)
        data = bytearray()
        while len(data) <= MAX_REPLY_BYTES:
            chunk = connection.recv(MAX_REPLY_BYTES + 1 - len(data))
            if not chunk:
                break
            data.extend(chunk)
            if data.endswith(b"\n"):
                break
        if not data or len(data) > MAX_REPLY_BYTES or not data.endswith(b"\n"):
            return "WORKER_UNAVAILABLE"
        response = json.loads(bytes(data[:-1]).decode("utf-8"))
        if (
            type(response) is not dict
            or response.get("decision") != "BLOCKED"
            or response.get("electrical_command_sent") is not False
            or response.get("control_enabled") is not False
            or type(response.get("reason_codes")) is not list
            or not response["reason_codes"]
            or not all(type(item) is str for item in response["reason_codes"])
            or response["reason_codes"][-1] != "POWER_DISPATCH_DISABLED"
        ):
            return "WORKER_UNTRUSTED_RESPONSE"
        # Only a small constant status is returned to the browser.
        return "WORKER_DENIED"
    except (OSError, ValueError, UnicodeError, TypeError):
        return "WORKER_UNAVAILABLE"
    finally:
        if connection is not None:
            connection.close()


__all__ = ("power_worker_deny_probe",)
