"""Durable, append-only denial journal owned by isolated Power Worker.

This ledger is for DENIED Unix IPC requests only. It is not a real electrical
dispatch ledger and must not be used as evidence that a command was sent.
"""
import json
import os
import re
from pathlib import Path
import stat
import time


JOURNAL_PATH = "/var/lib/openasicmanager-power/denials.jsonl"


class WorkerJournalError(RuntimeError):
    """Logging unavailable; worker must fail closed."""


def append_denial_event(
    *, peer_uid, reason, circuit=None, action=None, verified_operator=None,
    path=JOURNAL_PATH,
    timestamp=None,
):
    """Append and fsync one sanitized event before replying to the client.

    The caller must pass the kernel peer UID, not claimed browser identity.
    """
    if type(peer_uid) is not int or peer_uid < 0:
        raise WorkerJournalError("Invalid kernel peer UID")
    permitted = {
        "UNAUTHORIZED_PEER", "INVALID_IPC_MESSAGE",
        "HUMAN_ADMIN_AUTHORIZATION_NOT_VERIFIED", "IPC_UNAVAILABLE",
        "WORKER_INTERNAL_ERROR", "PHYSICAL_LINE_NOT_VERIFIED",
        "AUTHENTICATION_SERVICE_UNAVAILABLE", "PHYSICAL_MAPPING_UNAVAILABLE",
    }
    if type(reason) is not str or reason not in permitted:
        raise WorkerJournalError("Invalid denial reason")
    if type(circuit) is not str or len(circuit) > 16:
        circuit = None
    if type(action) is not str or action not in ("ON", "OFF"):
        action = None
    # Only an independently validated second-factor identity may be logged.
    if verified_operator is not None and (
        reason not in ("PHYSICAL_LINE_NOT_VERIFIED", "PHYSICAL_MAPPING_UNAVAILABLE")
        or type(verified_operator) is not str
        or re.fullmatch(r"[A-Za-z0-9._@-]{1,64}", verified_operator) is None
    ):
        raise WorkerJournalError("Unverified operator identity")
    if timestamp is None:
        timestamp = int(time.time())
    if type(timestamp) is not int or timestamp <= 0:
        raise WorkerJournalError("Invalid timestamp")
    if path != JOURNAL_PATH and not str(path).startswith("/tmp/"):
        # Allow isolated temporary test paths only, never arbitrary production
        # locations in the IPC protocol.
        raise WorkerJournalError("Unapproved journal path")
    target = Path(path)
    try:
        parent = target.parent
        owner = parent.lstat()
        if (not stat.S_ISDIR(owner.st_mode)
                or stat.S_ISLNK(owner.st_mode)
                or owner.st_uid != os.geteuid()
                or stat.S_IMODE(owner.st_mode) & 0o077):
            raise WorkerJournalError("Insecure worker journal directory")
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
        flags |= getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(target, flags, 0o600)
        try:
            details = os.fstat(fd)
            if (not stat.S_ISREG(details.st_mode)
                    or details.st_uid != os.geteuid()
                    or stat.S_IMODE(details.st_mode) != 0o600
                    or details.st_nlink != 1):
                raise WorkerJournalError("Insecure worker journal file")
            event = {
                "event": "POWER_IPC_DENIED",
                "timestamp": timestamp,
                "peer_uid": peer_uid,
                "circuit": circuit,
                "action": action,
                "verified_operator": verified_operator,
                "reason": reason,
                "electrical_command_sent": False,
            }
            line = (json.dumps(event, sort_keys=True, separators=(",", ":"))
                    + "\n").encode("utf-8")
            # Write must be complete, not partially accepted as a valid event.
            written = os.write(fd, line)
            if written != len(line):
                raise WorkerJournalError("Incomplete worker denial journal")
            os.fsync(fd)
        finally:
            os.close(fd)
    except WorkerJournalError:
        raise
    except OSError:
        raise WorkerJournalError("Worker denial journal unavailable") from None
    return True


__all__ = ("WorkerJournalError", "append_denial_event")
