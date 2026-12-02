"""Durable, append-only simulation event ledger for Power Control.

This is NOT a live execution log or authority to send commands.
Only records SIMULATED events in the existing private SQLite database.
No API routes, Tuya credentials, device IDs or network I/O.
"""
import os
import sqlite3

from power_devices.audit_store.repository import (
    PowerAuditError, _ensure_private_file, _validate_private_path,
)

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
