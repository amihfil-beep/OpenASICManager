"""Private, durable lifecycle ledger for future Tuya power attempts.

This module ONLY records lifecycle facts. It is not a dispatcher and never
connects to Tuya. Incomplete attempts after SEND_STARTED are UNKNOWN.
All events are immutable; duplicates and out-of-order writes fail closed.
"""
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import stat


DEFAULT_PATH = "/var/lib/openasicmanager-power/power-control-dispatch.sqlite3"
_REQUEST_ID = re.compile(r"[a-f0-9]{32}\Z")
_LABEL = re.compile(r"1\.(?:[1-9]|[12][0-9]|30)\Z")
_RESULTS = frozenset(("REJECTED", "UNKNOWN", "REPORTED_TARGET", "REPORTED_MISMATCH"))
_PHASES = ("PREPARED", "SEND_STARTED", "RESULT_REPORTED")


class DispatchAuditError(RuntimeError):
    """Sanitized persistence error: no authority to send commands."""


def _validate_path(path):
    target = Path(path)
    if target.name != "power-control-dispatch.sqlite3":
        raise DispatchAuditError("Invalid dispatch ledger filename")
    try:
        info = target.parent.lstat()
    except OSError:
        raise DispatchAuditError("Dispatch ledger directory unavailable") from None
    if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) & 0o077):
        raise DispatchAuditError("Dispatch ledger directory not private")
    if target.exists() or target.is_symlink():
        if target.is_symlink():
            raise DispatchAuditError("Dispatch ledger symlink denied")
        info = target.stat()
        if (not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1):
            raise DispatchAuditError("Dispatch ledger file not private")
    return target


def _open_private(path):
    target = _validate_path(path)
    flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(target, flags | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        try:
            fd = os.open(target, flags)
        except OSError:
            raise DispatchAuditError("Cannot open dispatch ledger") from None
    except OSError:
        raise DispatchAuditError("Cannot create dispatch ledger") from None
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise DispatchAuditError("Unsafe dispatch ledger")
    finally:
        os.close(fd)
    return target


def _connect(path):
    target = _open_private(path)
    conn = sqlite3.connect(str(target), timeout=5)
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS dispatch_attempt (
            id INTEGER PRIMARY KEY,
            request_hash TEXT NOT NULL UNIQUE,
            label TEXT NOT NULL,
            action TEXT NOT NULL CHECK(action IN ('ON','OFF')),
            created_at INTEGER NOT NULL,
            dispatch_enabled INTEGER NOT NULL DEFAULT 0 CHECK(dispatch_enabled = 0)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS dispatch_event (
            id INTEGER PRIMARY KEY,
            attempt_id INTEGER NOT NULL REFERENCES dispatch_attempt(id),
            phase TEXT NOT NULL CHECK(
                phase IN ('PREPARED','SEND_STARTED','RESULT_REPORTED')
            ),
            occurred_at INTEGER NOT NULL,
            outcome TEXT CHECK(
                outcome IN ('REJECTED','UNKNOWN',
                            'REPORTED_TARGET','REPORTED_MISMATCH')
            ),
            UNIQUE(attempt_id,phase)
        )
    """)
    for table in ("dispatch_attempt", "dispatch_event"):
        for action in ("UPDATE", "DELETE"):
            conn.execute(
                "CREATE TRIGGER IF NOT EXISTS "
                + table + "_deny_" + action.lower()
                + " BEFORE " + action + " ON " + table
                + " BEGIN SELECT RAISE(ABORT,'Immutable dispatch ledger'); END"
            )
    conn.commit()
    return conn


def record_dispatch_phase(
    *, request_id, label, action, phase, occurred_at,
    outcome=None, path=DEFAULT_PATH,
):
    """Record a phase under an immediate transaction; never transmit.

    PREPARED records an intent but does not permit a SEND_STARTED event:
    dispatch_enabled is permanently 0 in this release. Future physical
    dispatch requires a separately reviewed migration and authorization.
    """
    if type(request_id) is not str or _REQUEST_ID.fullmatch(request_id) is None:
        raise DispatchAuditError("Invalid request ID")
    if type(label) is not str or _LABEL.fullmatch(label) is None:
        raise DispatchAuditError("Invalid circuit")
    if action not in ("ON", "OFF") or type(action) is not str:
        raise DispatchAuditError("Invalid power action")
    if type(occurred_at) is not int or occurred_at <= 0:
        raise DispatchAuditError("Invalid timestamp")
    if phase not in _PHASES or type(phase) is not str:
        raise DispatchAuditError("Invalid phase")
    if (phase == "RESULT_REPORTED" and outcome not in _RESULTS
            or phase != "RESULT_REPORTED" and outcome is not None):
        raise DispatchAuditError("Invalid outcome")

    conn = None
    try:
        conn = _connect(path)
        conn.execute("BEGIN IMMEDIATE")
        key = hashlib.sha256(request_id.encode("ascii")).hexdigest()
        existing = conn.execute(
            "SELECT id, label, action, dispatch_enabled FROM dispatch_attempt "
            "WHERE request_hash=?", (key,),
        ).fetchone()
        if phase == "PREPARED":
            if existing is not None:
                raise DispatchAuditError("Replay denied")
            cursor = conn.execute(
                "INSERT INTO dispatch_attempt "
                "(request_hash,label,action,created_at) VALUES (?,?,?,?)",
                (key, label, action, occurred_at),
            )
            attempt_id = cursor.lastrowid
        else:
            if existing is None or existing[1:3] != (label, action):
                raise DispatchAuditError("Unknown attempt")
            attempt_id = existing[0]
            # Hard interlock: no real dispatch attempts or results may be
            # marked in this release candidate, even with synthetic inputs.
            if existing[3] != 1:
                raise DispatchAuditError("Physical dispatch permanently disabled")
            raise DispatchAuditError("Live dispatch lifecycle not implemented")
        conn.execute(
            "INSERT INTO dispatch_event "
            "(attempt_id,phase,occurred_at,outcome) VALUES (?,?,?,?)",
            (attempt_id, phase, occurred_at, outcome),
        )
        conn.commit()
        return {"attempt_id": attempt_id, "phase": phase,
                "dispatchable": False, "electrical_command_sent": False}
    except DispatchAuditError:
        raise
    except (OSError, sqlite3.Error):
        raise DispatchAuditError("Dispatch ledger write failed") from None
    finally:
        if conn is not None:
            conn.close()


def read_attempt_state(*, request_id, path=DEFAULT_PATH):
    """Read only: PREPARED is not sent, any started-but-unresolved is UNKNOWN."""
    if type(request_id) is not str or _REQUEST_ID.fullmatch(request_id) is None:
        raise DispatchAuditError("Invalid request ID")
    conn = None
    try:
        if not Path(path).exists():
            return "NOT_FOUND"
        conn = _connect(path)
        rows = conn.execute(
            "SELECT e.phase,e.outcome FROM dispatch_attempt a "
            "JOIN dispatch_event e ON e.attempt_id=a.id "
            "WHERE a.request_hash=? ORDER BY e.id",
            (hashlib.sha256(request_id.encode("ascii")).hexdigest(),),
        ).fetchall()
        phases = [row[0] for row in rows]
        if phases == ["PREPARED"]:
            return "NOT_SENT"
        if phases in (["PREPARED","SEND_STARTED"],
                      ["PREPARED","SEND_STARTED","RESULT_REPORTED"]):
            if phases[-1] != "RESULT_REPORTED":
                return "UNKNOWN"
            return rows[-1][1] if rows[-1][1] in _RESULTS else "UNKNOWN"
        return "UNKNOWN" if rows else "NOT_FOUND"
    except (OSError, sqlite3.Error):
        raise DispatchAuditError("Dispatch ledger read failed") from None
    finally:
        if conn is not None:
            conn.close()


__all__ = (
    "DispatchAuditError", "record_dispatch_phase", "read_attempt_state",
)
