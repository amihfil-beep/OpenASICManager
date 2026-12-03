"""Private durable Tuya control journal. SQLite is confined to persistence."""
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
import uuid

DB_PATH = "/var/lib/openasicmanager-tuya-control/operations.sqlite3"
CIRCUIT = re.compile(r"1\.(?:[1-9]|[12][0-9]|30)\Z")


class ControlFailure(RuntimeError):
    """Sanitized operator-visible failure."""


class CircuitJournal:
    """One outstanding attempt per circuit; uncertainty survives a restart."""

    def __init__(self, path=DB_PATH):
        self.path = path
        parent = Path(path).parent
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        mode = parent.lstat()
        if (mode.st_uid != os.geteuid()
                or stat.S_IMODE(mode.st_mode) != 0o700 or parent.is_symlink()):
            raise ControlFailure("UNSAFE_JOURNAL")
        if Path(path).is_symlink():
            raise ControlFailure("UNSAFE_JOURNAL")
        self.db = sqlite3.connect(path, isolation_level=None, timeout=5)
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS circuit (
            label TEXT PRIMARY KEY, status TEXT NOT NULL,
            action TEXT, request_id TEXT, updated_at INTEGER NOT NULL,
            CHECK(status IN ('CLEAN','SEND_STARTED','UNKNOWN'))
        )""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS event (
            id INTEGER PRIMARY KEY, circuit TEXT NOT NULL, action TEXT NOT NULL,
            phase TEXT NOT NULL, request_id TEXT NOT NULL, ts INTEGER NOT NULL
        )""")

    def state(self, label):
        row = self.db.execute("SELECT status FROM circuit WHERE label=?", (label,)).fetchone()
        return row[0] if row else "CLEAN"

    def begin(self, label, action, request_id):
        now = int(time.time())
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if self.state(label) != "CLEAN":
                raise ControlFailure("MANUAL_RECONCILIATION_REQUIRED")
            self.db.execute("""INSERT INTO circuit(label,status,action,request_id,updated_at)
                VALUES(?,'SEND_STARTED',?,?,?)
                ON CONFLICT(label) DO UPDATE SET status='SEND_STARTED',
                action=excluded.action,request_id=excluded.request_id,
                updated_at=excluded.updated_at""",
                (label, action, request_id, now))
            self.db.execute("INSERT INTO event(circuit,action,phase,request_id,ts) VALUES(?,?,?,?,?)",
                            (label,action,"SEND_STARTED",request_id,now))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def finish(self, label, action, request_id, confirmed):
        now = int(time.time())
        self.db.execute("BEGIN IMMEDIATE")
        try:
            new_state = "CLEAN" if confirmed else "UNKNOWN"
            changed = self.db.execute("""UPDATE circuit SET status=?,updated_at=?
                WHERE label=? AND action=? AND request_id=? AND status='SEND_STARTED'""",
                (new_state,now,label,action,request_id))
            if changed.rowcount != 1:
                raise ControlFailure("JOURNAL_STATE_MISMATCH")
            self.db.execute("INSERT INTO event(circuit,action,phase,request_id,ts) VALUES(?,?,?,?,?)",
                            (label,action,"REPORTED_TARGET" if confirmed else "UNKNOWN",request_id,now))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def release_after_manual_check(self, label):
        if CIRCUIT.fullmatch(label) is None:
            raise ControlFailure("INVALID_CIRCUIT")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if self.state(label) not in ("UNKNOWN", "SEND_STARTED"):
                raise ControlFailure("NOT_UNRECONCILED")
            self.db.execute("UPDATE circuit SET status='CLEAN',updated_at=? WHERE label=?",
                            (int(time.time()),label))
            self.db.execute("INSERT INTO event(circuit,action,phase,request_id,ts) VALUES(?,?,?,?,?)",
                            (label,"MANUAL","MANUAL_RECONCILED",uuid.uuid4().hex,int(time.time())))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise


