"""Crash-safe per-circuit reservation journal for a FUTURE power executor.

This is persistence only: no Tuya network client, no command sender, and no
authorization mechanism. Once a circuit is reserved, it stays locked until a
separately reviewed reconciliation implementation is available. In particular
a process restart cannot clear a possible SEND_STARTED operation.
"""
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import stat

LEDGER_NAME = "power-operation-locks.sqlite3"
DEFAULT_PATH = "/var/lib/openasicmanager-power/" + LEDGER_NAME
_REQUEST = re.compile(r"[0-9a-f]{32}\Z")
_LABEL = re.compile(r"1\.(?:[1-9]|[12][0-9]|30)\Z")
_ACTIONS = frozenset(("OFF", "ON"))
_RESULTS = frozenset((
    "UNKNOWN", "REJECTED", "REPORTED_TARGET", "REPORTED_MISMATCH",
))


class CircuitLockError(RuntimeError):
    """Unsafe or conflicting circuit reservation; never grant a power action."""


def _open_private(path):
    if type(path) is not str:
        raise CircuitLockError("Invalid circuit ledger path")
    target = Path(path)
    if target.name != LEDGER_NAME or not target.is_absolute():
        raise CircuitLockError("Invalid circuit ledger path")
    try:
        folder = target.parent.lstat()
        if (not stat.S_ISDIR(folder.st_mode)
                or stat.S_ISLNK(folder.st_mode)
                or folder.st_uid != os.geteuid()
                or stat.S_IMODE(folder.st_mode) & 0o077):
            raise CircuitLockError("Unsafe circuit ledger directory")
        if target.is_symlink():
            raise CircuitLockError("Unsafe circuit ledger file")
        if target.exists():
            info = target.lstat()
            if (not stat.S_ISREG(info.st_mode)
                    or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) != 0o600
                    or info.st_nlink != 1):
                raise CircuitLockError("Unsafe circuit ledger file")
        flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(target, flags | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            fd = os.open(target, flags)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode)
                    or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) != 0o600
                    or info.st_nlink != 1):
                raise CircuitLockError("Unsafe circuit ledger file")
        finally:
            os.close(fd)
    except CircuitLockError:
        raise
    except OSError:
        raise CircuitLockError("Circuit ledger unavailable") from None
    return target


def _connect(path):
    target = _open_private(path)
    try:
        db = sqlite3.connect(str(target), timeout=5, isolation_level=None)
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA busy_timeout=5000")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("""
            CREATE TABLE IF NOT EXISTS circuit_attempt (
              id INTEGER PRIMARY KEY,
              request_hash TEXT NOT NULL UNIQUE,
              label TEXT NOT NULL,
              action TEXT NOT NULL CHECK(action IN ('ON','OFF')),
              state TEXT NOT NULL DEFAULT 'RESERVED' CHECK(state IN
                  ('RESERVED','SEND_STARTED','AWAITING_RECONCILIATION')),
              created_at INTEGER NOT NULL,
              outcome TEXT CHECK(outcome IN
                  ('UNKNOWN','REJECTED','REPORTED_TARGET','REPORTED_MISMATCH'))
            )
        """)
        db.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS one_unreconciled_per_circuit
            ON circuit_attempt(label)
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS circuit_attempt_event (
              id INTEGER PRIMARY KEY,
              attempt_id INTEGER NOT NULL REFERENCES circuit_attempt(id),
              phase TEXT NOT NULL CHECK(phase IN (
                'RESERVED','SEND_STARTED','RESULT_REPORTED')),
              occurred_at INTEGER NOT NULL,
              outcome TEXT CHECK(outcome IN
                ('UNKNOWN','REJECTED','REPORTED_TARGET','REPORTED_MISMATCH')),
              UNIQUE(attempt_id,phase)
            )
        """)
        for operation in ("UPDATE", "DELETE"):
            db.execute(
                "CREATE TRIGGER IF NOT EXISTS circuit_attempt_event_deny_"
                + operation.lower() + " BEFORE " + operation
                + " ON circuit_attempt_event BEGIN SELECT "
                "RAISE(ABORT,'Immutable operation history'); END"
            )
        return db
    except (sqlite3.Error, OSError):
        raise CircuitLockError("Circuit ledger initialization failed") from None


def _valid_request(request_id):
    return type(request_id) is str and _REQUEST.fullmatch(request_id) is not None


def _hash(request_id):
    return hashlib.sha256(request_id.encode("ascii")).hexdigest()


def reserve_circuit(*, request_id, label, action, now, path=DEFAULT_PATH):
    """Atomic reservation per circuit. No dispatch or lease expiry."""
    if (not _valid_request(request_id)
            or type(label) is not str or _LABEL.fullmatch(label) is None
            or type(action) is not str or action not in _ACTIONS
            or type(now) is not int or now <= 0):
        raise CircuitLockError("Invalid circuit reservation")
    db = None
    try:
        db = _connect(path)
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "INSERT INTO circuit_attempt "
            "(request_hash,label,action,created_at) VALUES (?,?,?,?)",
            (_hash(request_id), label, action, now),
        )
        db.execute(
            "INSERT INTO circuit_attempt_event "
            "(attempt_id,phase,occurred_at) VALUES (?,?,?)",
            (row.lastrowid, "RESERVED", now),
        )
        db.commit()
        return {
            "state": "RESERVED", "circuit_locked": True,
            "dispatchable": False, "electrical_command_sent": False,
        }
    except (sqlite3.Error, OSError):
        raise CircuitLockError("Circuit already reserved or ledger unavailable") from None
    finally:
        if db is not None:
            db.close()


def record_execution_phase(
    *, request_id, phase, now, outcome=None, path=DEFAULT_PATH,
):
    """Record ordered facts; caller must never treat this as authorization.

    SEND_STARTED MUST be committed before a separate executor's potential
    network call. Any crash afterwards requires reconciliation, not replay.
    """
    if (not _valid_request(request_id)
            or type(now) is not int or now <= 0
            or type(phase) is not str
            or phase not in ("SEND_STARTED", "RESULT_REPORTED")
            or (phase == "SEND_STARTED" and outcome is not None)
            or (phase == "RESULT_REPORTED"
                and (type(outcome) is not str or outcome not in _RESULTS))):
        raise CircuitLockError("Invalid execution phase")
    db = None
    try:
        db = _connect(path)
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT id,state,created_at FROM circuit_attempt WHERE request_hash=?",
            (_hash(request_id),),
        ).fetchone()
        if row is None:
            raise CircuitLockError("Unknown attempt")
        attempt_id, state, created_at = row
        next_state = (
            "SEND_STARTED" if phase == "SEND_STARTED"
            else "AWAITING_RECONCILIATION"
        )
        expected = "RESERVED" if phase == "SEND_STARTED" else "SEND_STARTED"
        if state != expected or now < created_at:
            raise CircuitLockError("Out-of-order execution phase")
        db.execute(
            "UPDATE circuit_attempt SET state=?, outcome=? WHERE id=? AND state=?",
            (next_state, outcome, attempt_id, expected),
        )
        db.execute(
            "INSERT INTO circuit_attempt_event "
            "(attempt_id,phase,occurred_at,outcome) VALUES (?,?,?,?)",
            (attempt_id, phase, now, outcome),
        )
        db.commit()
        return {
            "state": next_state, "circuit_locked": True,
            "dispatchable": False, "electrical_command_sent": None,
        }
    except CircuitLockError:
        raise
    except (sqlite3.Error, OSError):
        raise CircuitLockError("Circuit execution journal unavailable") from None
    finally:
        if db is not None:
            db.close()


def inspect_circuit_lock(*, label, path=DEFAULT_PATH):
    """Read lock state; no method releases it without a future review."""
    if type(label) is not str or _LABEL.fullmatch(label) is None:
        raise CircuitLockError("Invalid circuit label")
    if not Path(path).exists():
        return {"locked": False, "state": "UNRESERVED"}
    db = None
    try:
        db = _connect(path)
        row = db.execute(
            "SELECT state,outcome FROM circuit_attempt WHERE label=?", (label,),
        ).fetchone()
        return {
            "locked": row is not None,
            "state": "UNRESERVED" if row is None else row[0],
            "outcome": None if row is None else row[1],
        }
    except (sqlite3.Error, OSError):
        raise CircuitLockError("Circuit ledger inspection failed") from None
    finally:
        if db is not None:
            db.close()


__all__ = (
    "CircuitLockError", "reserve_circuit", "record_execution_phase",
    "inspect_circuit_lock",
)
