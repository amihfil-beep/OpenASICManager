"""M4d/2 durable *proposal* ledger for pinned module version selection.

This module never calls systemctl and never changes the active service.
A proposal is not an activation. Recovery is deliberately manual.
"""
import re
import sqlite3
import time
import uuid
from pathlib import Path

from module_sdk.manifest import SLUG_RE


_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_STATES = frozenset({"STAGED", "RECOVERY_REQUIRED"})
_SCHEMA = """
CREATE TABLE IF NOT EXISTS module_version_selection (
 slug TEXT PRIMARY KEY NOT NULL,
 current_digest TEXT,
 previous_digest TEXT,
 candidate_digest TEXT NOT NULL,
 operation_id TEXT NOT NULL UNIQUE,
 state TEXT NOT NULL CHECK (state IN ('STAGED','RECOVERY_REQUIRED')),
 operator TEXT NOT NULL,
 created_at INTEGER NOT NULL,
 updated_at INTEGER NOT NULL
)
"""


class VersionSelectionError(ValueError):
    """Version selection is refused or needs manual reconciliation."""


def _identity(slug, digest):
    if (type(slug) is not str or len(slug) > 48
            or SLUG_RE.fullmatch(slug) is None
            or type(digest) is not str or _DIGEST.fullmatch(digest) is None):
        raise VersionSelectionError("Invalid version identity")


def _digest_or_none(value):
    if value is not None and (type(value) is not str or
                              _DIGEST.fullmatch(value) is None):
        raise VersionSelectionError("Invalid current version")


class VersionSelectionLedger:
    """Transactions enforce one pending proposal per module across restarts."""

    def __init__(self, path):
        self.path = Path(path)

    def _conn(self):
        conn = sqlite3.connect(str(self.path), isolation_level=None, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=FULL")
        return conn

    def initialize(self):
        with self._conn() as conn:
            conn.execute(_SCHEMA)

    def get(self, slug):
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM module_version_selection WHERE slug=?",
                (slug,),
            ).fetchone()
        return dict(row) if row is not None else None

    def propose(self, *, slug, candidate_digest, current_digest=None,
                operator=""):
        """Durable proposal; no writes to the selected or running service."""
        _identity(slug, candidate_digest)
        _digest_or_none(current_digest)
        if candidate_digest == current_digest:
            raise VersionSelectionError("Candidate is already current")
        if operator != "asicadmin":
            raise VersionSelectionError("Administrator approval required")
        operation_id = str(uuid.uuid4())
        with self._conn() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                existing = conn.execute(
                    "SELECT operation_id FROM module_version_selection WHERE slug=?",
                    (slug,),
                ).fetchone()
                if existing is not None:
                    raise VersionSelectionError(
                        "Existing selection must be manually reconciled"
                    )
                now = int(time.time())
                conn.execute(
                    "INSERT INTO module_version_selection "
                    "(slug,current_digest,previous_digest,candidate_digest,"
                    " operation_id,state,operator,created_at,updated_at) "
                    "VALUES (?,?,?,?,?,'STAGED',?,?,?)",
                    (slug, current_digest, current_digest, candidate_digest,
                     operation_id, operator, now, now),
                )
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        return {"slug": slug, "operation_id": operation_id,
                "candidate_digest": candidate_digest, "state": "STAGED",
                "activated": False}

    def mark_uncertain(self, *, slug, operation_id, operator):
        """Mark uncertain state; never silently roll back or retry."""
        if operator != "asicadmin":
            raise VersionSelectionError("Administrator approval required")
        try:
            if str(uuid.UUID(operation_id)) != operation_id:
                raise ValueError("Noncanonical operation ID")
        except (ValueError, TypeError, AttributeError):
            raise VersionSelectionError("Invalid operation ID") from None
        with self._conn() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                changed = conn.execute(
                    "UPDATE module_version_selection "
                    "SET state='RECOVERY_REQUIRED',updated_at=? "
                    "WHERE slug=? AND operation_id=? AND state='STAGED'",
                    (int(time.time()), slug, operation_id),
                )
                if changed.rowcount != 1:
                    raise VersionSelectionError(
                        "Selection missing, changed or already uncertain"
                    )
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        return {"slug": slug, "state": "RECOVERY_REQUIRED",
                "activated": False}

    def discard_unactivated(self, *, slug, operation_id, operator):
        """Discard only a STAGED proposal; cannot clear uncertain outcomes."""
        if operator != "asicadmin":
            raise VersionSelectionError("Administrator approval required")
        with self._conn() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                changed = conn.execute(
                    "DELETE FROM module_version_selection "
                    "WHERE slug=? AND operation_id=? AND state='STAGED'",
                    (slug, operation_id),
                )
                if changed.rowcount != 1:
                    raise VersionSelectionError("Selection cannot be discarded")
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        return {"slug": slug, "state": "DISCARDED",
                "activated": False}
