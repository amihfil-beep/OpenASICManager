"""M4d/5 durable simulation attempts: never authorizes or invokes systemctl.

The production version selection ledger remains STAGED throughout simulation.
Each operation can be simulated only once, including after process restart.
An interrupted simulation remains RECOVERY_REQUIRED until manual inspection.
"""
import sqlite3
import time
import uuid
from pathlib import Path


_SCHEMA = """
CREATE TABLE IF NOT EXISTS module_activation_simulation (
    operation_id TEXT PRIMARY KEY NOT NULL,
    slug TEXT NOT NULL,
    candidate_digest TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN
        ('RUNNING','PASSED','RECOVERY_REQUIRED')),
    started_at INTEGER NOT NULL,
    finished_at INTEGER,
    health_verified INTEGER NOT NULL DEFAULT 0
)
"""


class SimulationLedgerError(ValueError):
    """Unsafe or duplicate simulation attempt."""


class PowerSimulationLedger:
    def __init__(self, path):
        self.path = Path(path)

    def _conn(self):
        conn = sqlite3.connect(str(self.path), isolation_level=None, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=FULL")
        return conn

    def initialize(self):
        with self._conn() as db:
            db.execute(_SCHEMA)

    def get(self, operation_id):
        with self._conn() as db:
            row = db.execute(
                "SELECT * FROM module_activation_simulation WHERE operation_id=?",
                (operation_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    def begin(self, *, operation_id, slug, candidate_digest):
        try:
            if str(uuid.UUID(operation_id)) != operation_id:
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            raise SimulationLedgerError("Invalid simulation operation") from None
        with self._conn() as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    "INSERT INTO module_activation_simulation "
                    "(operation_id,slug,candidate_digest,state,started_at) "
                    "VALUES (?,?,?,'RUNNING',?)",
                    (operation_id, slug, candidate_digest, int(time.time())),
                )
                db.execute("COMMIT")
            except sqlite3.IntegrityError:
                db.execute("ROLLBACK")
                raise SimulationLedgerError("Simulation already attempted") from None
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def finish(self, *, operation_id, passed):
        if type(passed) is not bool:
            raise SimulationLedgerError("Invalid simulation outcome")
        state = "PASSED" if passed else "RECOVERY_REQUIRED"
        with self._conn() as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                result = db.execute(
                    "UPDATE module_activation_simulation "
                    "SET state=?,finished_at=?,health_verified=? "
                    "WHERE operation_id=? AND state='RUNNING'",
                    (state, int(time.time()), int(passed), operation_id),
                )
                if result.rowcount != 1:
                    raise SimulationLedgerError("Simulation state changed")
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
        return state
