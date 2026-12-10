"""M4d/7 durable recovery journal: manual-only, one stop attempt per activation.

Recovery never removes or overwrites the original STARTING/READY/RECOVERY_REQUIRED
activation record. An interruption permanently fences unattended retries.
"""
import sqlite3
import time
import uuid
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS power_staging_recovery (
    operation_id TEXT PRIMARY KEY NOT NULL,
    activation_state TEXT NOT NULL,
    candidate_digest TEXT NOT NULL,
    operator TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN
        ('STOP_PENDING','STOP_VERIFIED','MANUAL_REVIEW')),
    observed_pid INTEGER,
    started_at INTEGER NOT NULL,
    completed_at INTEGER
)
"""


class StagingRecoveryLedgerError(ValueError):
    """Refused duplicate or invalid manual recovery."""


class StagingRecoveryLedger:
    def __init__(self, path):
        self.path = Path(path)

    def _conn(self):
        conn = sqlite3.connect(str(self.path), timeout=5.0,
                               isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=FULL")
        return conn

    def initialize(self):
        with self._conn() as db:
            db.execute(_SCHEMA)

    def get(self, operation_id):
        with self._conn() as db:
            result = db.execute(
                "SELECT * FROM power_staging_recovery WHERE operation_id=?",
                (operation_id,),
            ).fetchone()
            return dict(result) if result is not None else None

    def begin(self, *, operation_id, activation_state, candidate_digest,
              operator, observed_pid):
        try:
            if str(uuid.UUID(operation_id)) != operation_id:
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            raise StagingRecoveryLedgerError("Invalid activation operation") from None
        if (operator != "asicadmin"
                or activation_state not in
                ("STARTING", "READY", "RECOVERY_REQUIRED")
                or type(candidate_digest) is not str
                or len(candidate_digest) != 64
                or any(c not in "0123456789abcdef" for c in candidate_digest)
                or type(observed_pid) is not int or observed_pid < 0):
            raise StagingRecoveryLedgerError("Invalid manual recovery evidence")
        with self._conn() as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    "INSERT INTO power_staging_recovery "
                    "(operation_id,activation_state,candidate_digest,operator,"
                    "state,observed_pid,started_at) "
                    "VALUES (?,?,?,?, 'STOP_PENDING', ?,?)",
                    (operation_id, activation_state, candidate_digest,
                     operator, observed_pid, int(time.time())),
                )
                db.execute("COMMIT")
            except sqlite3.IntegrityError:
                db.execute("ROLLBACK")
                raise StagingRecoveryLedgerError(
                    "Recovery has already been attempted"
                ) from None
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def finish(self, *, operation_id, stopped):
        if type(stopped) is not bool:
            raise StagingRecoveryLedgerError("Invalid stop verification")
        state = "STOP_VERIFIED" if stopped else "MANUAL_REVIEW"
        with self._conn() as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                updated = db.execute(
                    "UPDATE power_staging_recovery "
                    "SET state=?,completed_at=? "
                    "WHERE operation_id=? AND state='STOP_PENDING'",
                    (state, int(time.time()), operation_id),
                )
                if updated.rowcount != 1:
                    raise StagingRecoveryLedgerError(
                        "Recovery is not pending or is already completed"
                    )
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
        return state
