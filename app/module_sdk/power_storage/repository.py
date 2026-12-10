"""Durable, fail-closed idempotency ledger for the isolated Power service.

The ledger never touches Tuya or hardware. A reserved request is UNKNOWN
until a *separate* trusted executor explicitly records the final decision.
Pending requests remain UNKNOWN across crashes and are never auto-replayed.
"""
import json
import re
import sqlite3
import time
import uuid
from hashlib import sha256
from pathlib import Path


class PowerLedgerError(ValueError):
    """Invalid or conflicting power command; never automatically retry."""


SCHEMA = """
CREATE TABLE IF NOT EXISTS power_command_journal (
  request_id TEXT PRIMARY KEY NOT NULL,
  payload_sha256 TEXT NOT NULL,
  device TEXT NOT NULL,
  action TEXT NOT NULL CHECK(action IN ('ON', 'OFF')),
  actor TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('PENDING','FINAL')),
  decision TEXT NOT NULL CHECK(decision IN
    ('UNKNOWN','BLOCKED','REPORTED_TARGET','ALREADY_SET')),
  created_at INTEGER NOT NULL,
  finished_at INTEGER
);
CREATE INDEX IF NOT EXISTS power_command_journal_created
  ON power_command_journal(created_at);
"""
CIRCUIT = re.compile(r"1\.(?:[1-9]|[12][0-9]|30)\Z")
FINAL_DECISIONS = frozenset({"BLOCKED", "REPORTED_TARGET", "ALREADY_SET", "UNKNOWN"})
FIELDS = frozenset({"version", "request_id", "device", "action", "actor"})


def validate_request(value):
    if (type(value) is not dict or set(value) != FIELDS
            or type(value["version"]) is not int or value["version"] != 1
            or type(value["request_id"]) is not str
            or type(value["device"]) is not str
            or CIRCUIT.fullmatch(value["device"]) is None
            or value["device"] == "1.15"  # not physically installed in this deployment
            or type(value["action"]) is not str or value["action"] not in ("ON", "OFF")
            or value["actor"] != "asicadmin"):
        raise PowerLedgerError("Invalid or unauthorized power command")
    try:
        if str(uuid.UUID(value["request_id"])) != value["request_id"]:
            raise ValueError("Noncanonical UUID")
    except (ValueError, AttributeError):
        raise PowerLedgerError("Invalid request identifier") from None
    return value


def fingerprint(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(data.encode("ascii")).hexdigest()


class PowerJournal:
    """Single-writer transactions protect duplicates across service processes."""

    def __init__(self, path):
        self.path = Path(path)

    def _connect(self):
        conn = sqlite3.connect(str(self.path), timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=FULL")
        return conn

    def initialize(self):
        # Directory creation and ownership are deployment responsibilities.
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def reserve(self, request):
        """Return (new, decision). Existing identical ID never gets dispatched."""
        req = validate_request(request)
        digest = fingerprint(req)
        with self._connect() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT payload_sha256, status, decision "
                    "FROM power_command_journal WHERE request_id=?",
                    (req["request_id"],),
                ).fetchone()
                if row is not None:
                    if row["payload_sha256"] != digest:
                        raise PowerLedgerError("Request ID reused with different payload")
                    conn.execute("COMMIT")
                    # An in-flight or crash-interrupted command remains UNKNOWN.
                    return False, row["decision"] if row["status"] == "FINAL" else "UNKNOWN"
                conn.execute(
                    "INSERT INTO power_command_journal "
                    "(request_id,payload_sha256,device,action,actor,status,decision,created_at) "
                    "VALUES (?,?,?,?,?,'PENDING','UNKNOWN',?)",
                    (req["request_id"], digest, req["device"], req["action"],
                     req["actor"], int(time.time())),
                )
                conn.execute("COMMIT")
                return True, "UNKNOWN"
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def complete(self, request_id, decision):
        """Finalise once. A crash before this call leaves the request UNKNOWN."""
        if decision not in FINAL_DECISIONS:
            raise PowerLedgerError("Invalid final decision")
        try:
            canonical = str(uuid.UUID(request_id))
        except (ValueError, TypeError, AttributeError):
            raise PowerLedgerError("Invalid request ID") from None
        if canonical != request_id:
            raise PowerLedgerError("Noncanonical request ID")
        with self._connect() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                changed = conn.execute(
                    "UPDATE power_command_journal "
                    "SET status='FINAL', decision=?, finished_at=? "
                    "WHERE request_id=? AND status='PENDING'",
                    (decision, int(time.time()), request_id),
                )
                if changed.rowcount != 1:
                    raise PowerLedgerError("Command not pending; cannot complete twice")
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def get(self, request_id):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT request_id, status, decision FROM power_command_journal "
                "WHERE request_id=?", (request_id,),
            ).fetchone()
            return dict(row) if row is not None else None
