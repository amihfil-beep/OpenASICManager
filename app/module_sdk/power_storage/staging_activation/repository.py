"""M4d/6: durable, single-attempt staging systemd activation journal.

No automatic retries, rollback, physical commands, or unit installation.
An interrupted STARTING operation remains unresolved until manual inspection.
"""
import sqlite3
import time
import uuid
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS power_staging_activation (
    operation_id TEXT PRIMARY KEY NOT NULL,
    slug TEXT NOT NULL CHECK(slug='power'),
    candidate_digest TEXT NOT NULL,
    previous_digest TEXT,
    state TEXT NOT NULL CHECK(state IN
        ('STARTING','READY','RECOVERY_REQUIRED')),
    main_pid INTEGER,
    started_at INTEGER NOT NULL,
    completed_at INTEGER
)
"""


class StagingActivationLedgerError(ValueError):
    """Refused duplicate or invalid staging activation attempt."""


class StagingActivationLedger:
    def __init__(self, path):
        self.path = Path(path)

    def _conn(self):
        db = sqlite3.connect(str(self.path), timeout=5.0,
                             isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=5000")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def initialize(self):
        with self._conn() as db:
            db.execute(_SCHEMA)

    def get(self, operation_id):
        with self._conn() as db:
            row = db.execute(
                "SELECT * FROM power_staging_activation WHERE operation_id=?",
                (operation_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    def begin(self, *, operation_id, candidate_digest, previous_digest):
        try:
            if str(uuid.UUID(operation_id)) != operation_id:
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            raise StagingActivationLedgerError("Invalid activation UUID") from None
        with self._conn() as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                # One physical service: no second activation until independently
                # reconciled, even with a different operation UUID.
                if db.execute(
                    "SELECT 1 FROM power_staging_activation LIMIT 1"
                ).fetchone() is not None:
                    raise StagingActivationLedgerError(
                        "Existing activation needs manual reconciliation"
                    )
                db.execute(
                    "INSERT INTO power_staging_activation "
                    "(operation_id,slug,candidate_digest,previous_digest,"
                    "state,started_at) VALUES (?,?,?,?,'STARTING',?)",
                    (operation_id, "power", candidate_digest,
                     previous_digest, int(time.time())),
                )
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
        return "STARTING"

    def finish(self, *, operation_id, main_pid=None, healthy):
        if type(healthy) is not bool or (healthy and
            (type(main_pid) is not int or main_pid < 1)):
            raise StagingActivationLedgerError("Invalid readiness outcome")
        state = "READY" if healthy else "RECOVERY_REQUIRED"
        with self._conn() as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                result = db.execute(
                    "UPDATE power_staging_activation "
                    "SET state=?,main_pid=?,completed_at=? "
                    "WHERE operation_id=? AND state='STARTING'",
                    (state, main_pid if healthy else None, int(time.time()),
                     operation_id),
                )
                if result.rowcount != 1:
                    raise StagingActivationLedgerError(
                        "Activation already completed or missing"
                    )
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
        return state
