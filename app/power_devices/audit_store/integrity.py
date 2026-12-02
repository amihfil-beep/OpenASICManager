"""Read-only integrity inspection for the offline private power audit.

This is structural/SQLite consistency checking, NOT a cryptographic
attestation against privileged filesystem tampering. No dispatch capability.
"""
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from urllib.parse import quote

from power_devices.audit_store.repository import PowerAuditError, _validate_private_path


_HASH = re.compile(r"[0-9a-f]{64}\Z")
_REASON = re.compile(r"[A-Z][A-Z0-9_]{0,79}\Z")
_TRIGGERS = {
    "power_control_review_immutable_update": "before update",
    "power_control_review_immutable_delete": "before delete",
}


def verify_control_audit(path):
    """Return sanitized summary or fail closed; never create/repair a file."""
    path = _validate_private_path(path)
    try:
        # lstat rejects a symlink rather than following it.
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1):
            raise PowerAuditError("Unsafe audit file permissions")
    except OSError:
        raise PowerAuditError("Audit file unavailable") from None

    connection = None
    try:
        uri = "file:" + quote(str(Path(path).absolute()), safe="/") + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=5)
        connection.execute("PRAGMA query_only=ON")
        check = connection.execute("PRAGMA integrity_check").fetchall()
        if check != [("ok",)]:
            raise PowerAuditError("Audit database integrity failed")

        tables = connection.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table'"
            " AND name='power_control_review'"
        ).fetchall()
        if len(tables) != 1:
            raise PowerAuditError("Power audit schema missing")
        ddl = " ".join((tables[0][1] or "").lower().split())
        for clause in ("request_hash text not null unique",
                       "dispatch_attempted integer not null default 0",
                       "check(dispatch_attempted = 0)"):
            if clause not in ddl:
                raise PowerAuditError("Power audit safety constraint missing")

        for name, operation in _TRIGGERS.items():
            rows = connection.execute(
                "SELECT sql FROM sqlite_master"
                " WHERE type='trigger' AND name=?", (name,)
            ).fetchall()
            if len(rows) != 1:
                raise PowerAuditError("Power audit immutability trigger missing")
            sql = " ".join((rows[0][0] or "").lower().split())
            if (operation not in sql or "on power_control_review" not in sql
                    or "raise(abort" not in sql):
                raise PowerAuditError("Power audit immutability trigger invalid")

        last_id = 0
        count = 0
        for row in connection.execute(
            "SELECT id, created_at, request_hash, actor, circuit_label,"
            " desired_state, decision, reason_codes, dispatch_attempted"
            " FROM power_control_review ORDER BY id"
        ):
            identifier, created, digest, actor, label, target, decision, raw, attempted = row
            if (type(identifier) is not int or identifier <= last_id
                    or type(created) is not int or created <= 0
                    or not isinstance(digest, str) or not _HASH.fullmatch(digest)
                    or not isinstance(actor, str) or not actor
                    or not isinstance(label, str) or not re.fullmatch(r"1\.(?:[1-9]|[12][0-9]|30)", label)
                    or target not in ("ON", "OFF")
                    or decision not in ("BLOCKED", "REVIEW_ONLY")
                    or type(attempted) is not int or attempted != 0):
                raise PowerAuditError("Power audit record invalid")
            reasons = json.loads(raw)
            if (not isinstance(reasons, list)
                    or any(not isinstance(item, str) or not _REASON.fullmatch(item) for item in reasons)
                    or (decision == "REVIEW_ONLY" and reasons)
                    or (decision == "BLOCKED" and not reasons)):
                raise PowerAuditError("Power audit reason codes invalid")
            last_id = identifier
            count += 1
        return {"integrity": "PASSED", "record_count": count,
                "dispatch_attempted": False, "read_only": True}
    except PowerAuditError:
        raise
    except (sqlite3.Error, OSError, TypeError, ValueError, json.JSONDecodeError):
        raise PowerAuditError("Power audit verification failed") from None
    finally:
        if connection is not None:
            connection.close()


__all__ = ("verify_control_audit",)
