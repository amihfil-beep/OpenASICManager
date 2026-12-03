"""Durable one-time approval nonce ledger for the isolated power boundary.

A consumed nonce prevents replay, but is NOT sufficient authorization to
switch electricity. The separate physical interlock stays permanently OFF.
Database lives in a dedicated private directory, not in the web database.
"""
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import stat


DEFAULT_PATH = "/var/lib/openasicmanager-power/approval-nonces.sqlite3"
_NONCE = re.compile(r"[a-f0-9]{32}\Z")
_LABEL = re.compile(r"1\.(?:[1-9]|[12][0-9]|30)\Z")
_ACTOR = re.compile(r"[A-Za-z0-9._@-]{1,64}\Z")


class NonceLedgerError(RuntimeError):
    """Refuse an invalid or repeated approval attempt."""


def _validate_file(path):
    item = Path(path)
    if item.name != "approval-nonces.sqlite3":
        raise NonceLedgerError("Unexpected nonce ledger filename")
    try:
        folder = item.parent.lstat()
        if (not stat.S_ISDIR(folder.st_mode)
                or stat.S_ISLNK(folder.st_mode)
                or folder.st_uid != os.geteuid()
                or stat.S_IMODE(folder.st_mode) & 0o077):
            raise NonceLedgerError("Nonce ledger directory is not private")
        if item.exists() or item.is_symlink():
            info = item.lstat()
            if (not stat.S_ISREG(info.st_mode)
                    or stat.S_ISLNK(info.st_mode)
                    or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) != 0o600
                    or info.st_nlink != 1):
                raise NonceLedgerError("Nonce ledger is not private")
    except OSError:
        raise NonceLedgerError("Nonce ledger directory unavailable") from None
    return item


def _connect(path):
    item = _validate_file(path)
    flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(item, flags | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        try:
            fd = os.open(item, flags)
        except OSError:
            raise NonceLedgerError("Nonce ledger unavailable") from None
    except OSError:
        raise NonceLedgerError("Nonce ledger unavailable") from None
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1):
            raise NonceLedgerError("Unsafe nonce ledger")
    finally:
        os.close(fd)
    conn = sqlite3.connect(str(item), timeout=5)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS consumed_nonce (
                nonce_hash TEXT PRIMARY KEY,
                actor TEXT NOT NULL,
                device TEXT NOT NULL,
                action TEXT NOT NULL CHECK(action IN ('ON','OFF')),
                consumed_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                power_authorized INTEGER NOT NULL DEFAULT 0
                    CHECK(power_authorized = 0)
            )
        """)
        for operation in ("UPDATE", "DELETE"):
            conn.execute(
                "CREATE TRIGGER IF NOT EXISTS consumed_nonce_deny_"
                + operation.lower() + " BEFORE " + operation
                + " ON consumed_nonce BEGIN SELECT "
                "RAISE(ABORT,'Immutable nonce ledger'); END"
            )
        conn.commit()
        return conn
    except BaseException:
        conn.close()
        raise


def consume_approval_nonce(
    *, nonce, actor, device, action, expires_at, now,
    proof_verified, path=DEFAULT_PATH,
):
    """Consume exactly once with SQLite durability; NEVER grant power access.

    The caller must pass the result of a separate proof verification. A True
    value is still not an independent authorization, operator approval or
    permission to send power. No nonce is persisted when proof is invalid.
    """
    if (type(nonce) is not str or _NONCE.fullmatch(nonce) is None
            or type(actor) is not str or _ACTOR.fullmatch(actor) is None
            or type(device) is not str or _LABEL.fullmatch(device) is None
            or type(action) is not str or action not in ("ON", "OFF")
            or type(expires_at) is not int or type(now) is not int
            or not 0 < now < expires_at
            or expires_at - now > 60
            or proof_verified is not True):
        raise NonceLedgerError("Approval nonce rejected")

    connection = None
    try:
        connection = _connect(path)
        connection.execute("BEGIN IMMEDIATE")
        digest = hashlib.sha256(nonce.encode("ascii")).hexdigest()
        connection.execute(
            "INSERT INTO consumed_nonce "
            "(nonce_hash,actor,device,action,consumed_at,expires_at) "
            "VALUES (?,?,?,?,?,?)",
            (digest, actor, device, action, now, expires_at),
        )
        connection.commit()
        return {
            "consumed": True,
            "dispatchable": False,
            "power_authorized": False,
        }
    except (sqlite3.IntegrityError, sqlite3.OperationalError, OSError):
        raise NonceLedgerError("Approval nonce unavailable or replayed") from None
    finally:
        if connection is not None:
            connection.close()


__all__ = ("NonceLedgerError", "consume_approval_nonce")
