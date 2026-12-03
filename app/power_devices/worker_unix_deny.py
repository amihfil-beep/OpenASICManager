"""Power Control worker IPC: deny-only Unix-domain boundary.

This standalone service has NO Tuya imports, secrets, device ID mapping,
privileged command sender or HTTP endpoints. Every request is refused.
Peer UID is checked by the kernel (SO_PEERCRED) before processing.
"""
import json
import os
from pathlib import Path
import pwd
import socket
import stat
import struct
import sys
import time

from power_devices.worker_policy import review_worker_proposal
from power_devices.worker_physical_manifest import (
    PhysicalManifestError, load_circuit_manifest,
)
from power_devices.worker_totp import verify_and_consume_otp, OperatorAuthError
from power_devices.worker_denial_journal import append_denial_event, WorkerJournalError


SOCKET_PATH = "/run/openasicmanager-power/control.sock"
MAX_REQUEST_BYTES = 2048
MAX_CONNECTION_SECONDS = 3


def _reply(reason):
    return json.dumps({
        "decision": "BLOCKED",
        "reason_codes": [reason, "POWER_DISPATCH_DISABLED"],
        "electrical_command_sent": False,
        "control_enabled": False,
    }, separators=(",", ":"), sort_keys=True).encode("ascii") + b"\n"


def _peer_identity(connection):
    """The kernel, not an X-Remote-User header, supplies the peer UID."""
    if not hasattr(socket, "SO_PEERCRED"):
        raise RuntimeError("Kernel peer credentials unavailable")
    raw = connection.getsockopt(
        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
    )
    return struct.unpack("3i", raw)


def _read_bounded_message(connection):
    """Read exactly one newline-delimited message on a stream socket.

    A Unix STREAM recv can return partial records. Reject extra bytes,
    missing framing, and requests that exceed the overall deadline.
    """
    deadline = time.monotonic() + MAX_CONNECTION_SECONDS
    message = bytearray()
    while True:
        seconds_left = deadline - time.monotonic()
        if seconds_left <= 0:
            return None
        connection.settimeout(seconds_left)
        try:
            chunk = connection.recv(MAX_REQUEST_BYTES + 1 - len(message))
        except socket.timeout:
            return None
        if not chunk:
            return None
        message.extend(chunk)
        if len(message) > MAX_REQUEST_BYTES:
            return None
        if b"\n" in chunk:
            return bytes(message) if message.endswith(b"\n") and message.count(b"\n") == 1 else None
        if len(message) == MAX_REQUEST_BYTES:
            return None


def deny_request(connection, *, expected_uid, journal=None):
    """Read at most one bounded line; NEVER dispatch an electrical command."""
    connection.settimeout(MAX_CONNECTION_SECONDS)
    peer_uid = -1

    def refuse(reason, proposal=None, verified_operator=None):
        # Persistence is mandatory for a started systemd worker. Failing
        # to write aborts the response; electricity remains unavailable.
        if journal is not None:
            journal(
                peer_uid=max(peer_uid, 0), reason=reason,
                circuit=(proposal.get("device") if type(proposal) is dict else None),
                action=(proposal.get("action") if type(proposal) is dict else None),
                verified_operator=verified_operator,
            )
        return _reply(reason)

    try:
        _pid, peer_uid, _peer_gid = _peer_identity(connection)
        if peer_uid != expected_uid:
            return refuse("UNAUTHORIZED_PEER")
        data = _read_bounded_message(connection)
        if data is None:
            return refuse("INVALID_IPC_MESSAGE")
        try:
            request = json.loads(data[:-1])
        except (ValueError, UnicodeError):
            return refuse("INVALID_IPC_MESSAGE")
        # Second-factor assessment is separate from preview and NEVER
        # grants electrical permission. The operator name is untrusted until
        # a secret known only to this worker is proven and consumed.
        if (type(request) is dict and request.get("operation") == "VERIFY_OPERATOR"
                and set(request) == {
                    "operation", "device", "action", "confirmation",
                    "operator", "otp",
                }):
            proposal = {
                "device": request["device"],
                "action": request["action"],
                "confirmation": request["confirmation"],
            }
            policy = review_worker_proposal(
                proposal, peer_uid=peer_uid, expected_uid=expected_uid,
            )
            if policy.reason_codes[0] == "INVALID_IPC_MESSAGE":
                return refuse("INVALID_IPC_MESSAGE")
            try:
                proven = verify_and_consume_otp(
                    operator=request["operator"], otp=request["otp"],
                )
            except OperatorAuthError:
                return refuse("AUTHENTICATION_SERVICE_UNAVAILABLE")
            if not proven:
                return refuse("HUMAN_ADMIN_AUTHORIZATION_NOT_VERIFIED")
            # This inventory comes from a worker-private file, NEVER IPC.
            # Even a complete local manifest cannot prove actual wiring.
            try:
                mappings = load_circuit_manifest()
                if proposal["device"] not in mappings:
                    return refuse(
                        "PHYSICAL_MAPPING_UNAVAILABLE", proposal,
                        verified_operator=request["operator"],
                    )
            except PhysicalManifestError:
                return refuse(
                    "PHYSICAL_MAPPING_UNAVAILABLE", proposal,
                    verified_operator=request["operator"],
                )
            return refuse(
                "PHYSICAL_LINE_NOT_VERIFIED", proposal,
                verified_operator=request["operator"],
            )
        # UID authenticates the connecting process only. The worker
        # independently validates the single-switch proposal and always
        # refuses it until separate human + hardware authorization exists.
        decision = review_worker_proposal(
            request, peer_uid=peer_uid, expected_uid=expected_uid,
        )
        return refuse(decision.reason_codes[0], request)
    except (OSError, ValueError, TypeError):
        return refuse("IPC_UNAVAILABLE")


def _prepare_socket_directory(path):
    parent = Path(path).parent
    details = parent.lstat()
    if not stat.S_ISDIR(details.st_mode) or stat.S_ISLNK(details.st_mode):
        raise RuntimeError("Unsafe worker runtime directory")
    if details.st_uid != os.geteuid():
        raise RuntimeError("Worker runtime directory owner mismatch")
    if details.st_mode & 0o007:
        raise RuntimeError("Worker runtime directory is publicly accessible")
    if Path(path).exists() or Path(path).is_symlink():
        raise RuntimeError("Worker socket path already exists")


def serve_forever(path=SOCKET_PATH, *, allowed_username="openasicmanager"):
    """Operator-run service: systemd owns runtime directory and restrictions.

    The socket is never silently unlinked, preventing stale-path attacks.
    Systemd must create a private runtime directory prior to startup.
    """
    if os.name != "posix" or not hasattr(socket, "SO_PEERCRED"):
        raise RuntimeError("Linux peer identity is required")
    if os.geteuid() == 0:
        raise RuntimeError("Worker must not run as root")
    if path != SOCKET_PATH:
        raise RuntimeError("Worker socket path must be fixed")
    expected_uid = pwd.getpwnam(allowed_username).pw_uid
    _prepare_socket_directory(path)
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        listener.bind(path)
        os.chmod(path, 0o660)
        listener.listen(8)
        while True:
            connection, _ = listener.accept()
            with connection:
                try:
                    connection.sendall(deny_request(
                        connection, expected_uid=expected_uid,
                        journal=append_denial_event,
                    ))
                except (OSError, TimeoutError, WorkerJournalError):
                    pass
    finally:
        listener.close()
        # systemd's RuntimeDirectory is removed at service stop.


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("Arguments are not accepted")
    serve_forever()
