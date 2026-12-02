"""Private, durable, fail-closed OFFLINE preview journal.

Separate from the ASIC action_log, whose errors are intentionally ignored.
This journal currently records simulation/review events only: it has NO
dispatch function, Cloud client, queue, HTTP route or privileged worker.
"""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat

from power_devices.control_safety import review_power_intent


class PowerAuditError(RuntimeError):
    """Fixed-safe failure; never expose database contents or secrets."""


def _validate_private_path(path):
    path = Path(path)
    if path.name != "power-control-audit.sqlite3":
        raise PowerAuditError("Invalid private audit file name")
    parent = path.parent
    try:
        info = parent.stat()
    except OSError:
        raise PowerAuditError("Private audit directory is unavailable") from None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
        raise PowerAuditError("Private audit directory owner invalid")
    if info.st_mode & 0o077:
        raise PowerAuditError("Private audit directory must exclude other users")
    if not info.st_mode & stat.S_IWUSR:
        raise PowerAuditError("Private audit directory is not writable")
    if parent.is_symlink():
        raise PowerAuditError("Private audit directory cannot be a symlink")
    return path


def _ensure_private_file(path):
    flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        try:
            fd = os.open(path, flags)
        except OSError:
            raise PowerAuditError("Cannot safely open audit file") from None
    except OSError:
        raise PowerAuditError("Cannot safely create audit file") from None
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_nlink != 1
        ):
            raise PowerAuditError("Unsafe audit file permissions")
    finally:
        os.close(fd)


def record_control_review(path, intent, evidence, *, now):
    """Commit sanitized review before returning. On failure RAISE and deny.

    No Tuya device IDs, URLs, credentials, command JSON or raw Cloud data
    are stored. Duplicate request IDs are rejected (replay protection).
    """
    review = review_power_intent(intent, evidence, now=now)
    file_path = _validate_private_path(path)
    _ensure_private_file(file_path)

    connection = None
    try:
        connection = sqlite3.connect(str(file_path), timeout=5)
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("PRAGMA busy_timeout=5000")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS power_control_review (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at INTEGER NOT NULL,
                request_hash TEXT NOT NULL UNIQUE,
                actor TEXT NOT NULL,
                circuit_label TEXT NOT NULL,
                desired_state TEXT NOT NULL CHECK(
                    desired_state IN ('ON', 'OFF')
                ),
                decision TEXT NOT NULL CHECK(
                    decision IN ('BLOCKED', 'REVIEW_ONLY')
                ),
                reason_codes TEXT NOT NULL,
                dispatch_attempted INTEGER NOT NULL DEFAULT 0
                    CHECK(dispatch_attempted = 0)
            )
        """)
        connection.execute("""
            CREATE TRIGGER IF NOT EXISTS power_control_review_immutable_update
            BEFORE UPDATE ON power_control_review
            BEGIN
                SELECT RAISE(ABORT, 'Power audit entries are immutable');
            END
        """)
        connection.execute("""
            CREATE TRIGGER IF NOT EXISTS power_control_review_immutable_delete
            BEFORE DELETE ON power_control_review
            BEGIN
                SELECT RAISE(ABORT, 'Power audit entries are immutable');
            END
        """)
        connection.commit()

        request_hash = hashlib.sha256(
            intent.request_key.encode("ascii")
        ).hexdigest()
        connection.execute("BEGIN IMMEDIATE")
        cursor = connection.execute("""
            INSERT INTO power_control_review (
                created_at, request_hash, actor, circuit_label,
                desired_state, decision, reason_codes, dispatch_attempted
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 0)
        """, (
            now,
            request_hash,
            intent.actor,
            review["device"],
            review["action"],
            review["decision"],
            json.dumps(review["reason_codes"], separators=(",", ":")),
        ))
        record_id = cursor.lastrowid
        connection.commit()
        check = connection.execute("""
            SELECT decision, dispatch_attempted
              FROM power_control_review
             WHERE id = ?
        """, (record_id,)).fetchone()
        if check != (review["decision"], 0):
            raise PowerAuditError("Private audit verification failed")
    except (sqlite3.Error, OSError):
        raise PowerAuditError("Private audit write failed: action denied") from None
    finally:
        if connection is not None:
            connection.close()
    return {
        **review,
        "audit_record_id": record_id,
        "audit_persisted": True,
    }


__all__ = ("PowerAuditError", "record_control_review")


_SIMULATED_RESULTS = frozenset((
    "SIMULATED_CONFIRMED",
    "SIMULATED_REJECTED",
    "SIMULATED_UNKNOWN",
    "SIMULATED_STATE_MISMATCH",
))
_PHASES = ("SIMULATION_PREPARED", "SIMULATION_ATTEMPTED", "SIMULATION_RESULT")


def append_simulation_event(path, review_id, phase, *, timestamp, outcome=None):
    """Persist exactly one ordered event, rejecting missing or replayed steps.

    PREPARED -> ATTEMPTED -> RESULT. Every event is immutable after commit.
    If the final event is missing, the result must be treated as UNKNOWN.
    """
    if type(review_id) is not int or review_id <= 0:
        raise PowerAuditError("Invalid review reference")
    if type(timestamp) is not int or timestamp <= 0:
        raise PowerAuditError("Invalid event timestamp")
    if phase not in _PHASES or type(phase) is not str:
        raise PowerAuditError("Invalid simulation phase")
    if phase == "SIMULATION_RESULT":
        if type(outcome) is not str or outcome not in _SIMULATED_RESULTS:
            raise PowerAuditError("Invalid simulated outcome")
    elif outcome is not None:
        raise PowerAuditError("Unexpected simulation outcome")

    file_path = _validate_private_path(path)
    if not os.path.exists(file_path):
        raise PowerAuditError("Private audit journal missing")
    _ensure_private_file(file_path)
    conn = None
    try:
        conn = sqlite3.connect(str(file_path), timeout=5)
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS power_control_simulation_event (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                review_id INTEGER NOT NULL,
                occurred_at INTEGER NOT NULL,
                phase TEXT NOT NULL CHECK(phase IN (
                    'SIMULATION_PREPARED',
                    'SIMULATION_ATTEMPTED',
                    'SIMULATION_RESULT'
                )),
                outcome TEXT CHECK(outcome IS NULL OR outcome IN (
                    'SIMULATED_CONFIRMED',
                    'SIMULATED_REJECTED',
                    'SIMULATED_UNKNOWN',
                    'SIMULATED_STATE_MISMATCH'
                )),
                UNIQUE(review_id, phase),
                FOREIGN KEY(review_id) REFERENCES power_control_review(id)
            )
        """)
        conn.execute("""
            CREATE TRIGGER IF NOT EXISTS power_simulation_event_immutable_update
            BEFORE UPDATE ON power_control_simulation_event
            BEGIN
                SELECT RAISE(ABORT, 'Power simulation history is immutable');
            END
        """)
        conn.execute("""
            CREATE TRIGGER IF NOT EXISTS power_simulation_event_immutable_delete
            BEFORE DELETE ON power_control_simulation_event
            BEGIN
                SELECT RAISE(ABORT, 'Power simulation history is immutable');
            END
        """)
        review = conn.execute(
            "SELECT decision, dispatch_attempted FROM power_control_review WHERE id=?",
            (review_id,),
        ).fetchone()
        if review != ("REVIEW_ONLY", 0):
            raise PowerAuditError("Simulation review not eligible")
        events = conn.execute(
            "SELECT phase, outcome FROM power_control_simulation_event "
            "WHERE review_id=? ORDER BY id", (review_id,),
        ).fetchall()
        index = _PHASES.index(phase)
        if len(events) != index or any(
            old_phase != _PHASES[position]
            for position, (old_phase, _) in enumerate(events)
        ):
            raise PowerAuditError("Simulation event sequence invalid")
        cursor = conn.execute(
            "INSERT INTO power_control_simulation_event "
            "(review_id, occurred_at, phase, outcome) VALUES (?,?,?,?)",
            (review_id, timestamp, phase, outcome),
        )
        conn.commit()
        check = conn.execute(
            "SELECT phase, outcome FROM power_control_simulation_event WHERE id=?",
            (cursor.lastrowid,),
        ).fetchone()
        if check != (phase, outcome):
            raise PowerAuditError("Simulation event verification failed")
        return {"event_id": cursor.lastrowid, "phase": phase, "outcome": outcome}
    except PowerAuditError:
        raise
    except (OSError, sqlite3.Error):
        raise PowerAuditError("Simulation audit persistence failed") from None
    finally:
        if conn is not None:
            conn.close()


__all__ = ("append_simulation_event",)
