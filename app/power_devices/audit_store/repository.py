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
