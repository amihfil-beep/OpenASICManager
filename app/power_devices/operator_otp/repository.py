"""Independent single-use TOTP verification for the isolated power worker.

This verifies a second factor, not electrical dispatch permission. The web
application never reads operator secrets or the replay database.
"""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import struct
import time


OPERATORS_PATH = "/etc/openasicmanager-power/operators.json"
REPLAY_PATH = "/var/lib/openasicmanager-power/operator-otp.sqlite3"
_USERNAME = re.compile(r"[A-Za-z0-9._@-]{1,64}\Z")
_OTP = re.compile(r"[0-9]{6}\Z")


class OperatorAuthError(RuntimeError):
    """Authentication not available, never treated as permission to switch."""


def _read_private_file(path):
    item = Path(path)
    try:
        p = item.parent.lstat()
        if (not stat.S_ISDIR(p.st_mode) or stat.S_ISLNK(p.st_mode)
                or p.st_uid != os.geteuid()
                or stat.S_IMODE(p.st_mode) & 0o077):
            raise OperatorAuthError("Credential directory must be private")
        info = item.lstat()
        if (not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1):
            raise OperatorAuthError("Credential file must be private")
        fd = os.open(item, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            if os.fstat(fd).st_ino != info.st_ino:
                raise OperatorAuthError("Credentials changed during open")
            data = os.read(fd, 8193)
            if len(data) > 8192:
                raise OperatorAuthError("Oversized credential file")
            return data
        finally:
            os.close(fd)
    except OperatorAuthError:
        raise
    except OSError:
        raise OperatorAuthError("Credential store unavailable") from None


def _totp(secret, counter):
    digest = hmac.new(secret, struct.pack(">Q", counter), hashlib.sha1).digest()
    index = digest[-1] & 15
    value = struct.unpack(">I", digest[index:index + 4])[0] & 0x7fffffff
    return str(value % 1000000).zfill(6)


def _secret_for(operator, path):
    try:
        data = json.loads(_read_private_file(path).decode("utf-8"))
        if type(data) is not dict or set(data) != {"operators"}:
            raise OperatorAuthError("Invalid credential store")
        operators = data["operators"]
        if type(operators) is not dict or len(operators) > 10:
            raise OperatorAuthError("Invalid operator configuration")
        encoded = operators.get(operator)
        if type(encoded) is not str:
            return None
        compact = encoded.upper().rstrip("=")
        secret = base64.b32decode(
            compact + "=" * (-len(compact) % 8), casefold=True,
        )
        if len(secret) < 20:
            raise OperatorAuthError("Operator secret too short")
        return secret
    except (UnicodeError, ValueError, KeyError, TypeError):
        raise OperatorAuthError("Invalid credential configuration") from None


def verify_and_consume_otp(
    *, operator, otp, now=None, credential_path=OPERATORS_PATH,
    replay_path=REPLAY_PATH,
):
    """Verify one operator OTP and durably consume its 30-second time step.

    No remote identity headers are trusted. A successful result establishes
    possession of the operator's separate second factor only. Worker policy,
    physical safety and live dispatch remain independent and disabled.
    """
    if (type(operator) is not str or _USERNAME.fullmatch(operator) is None
            or type(otp) is not str or _OTP.fullmatch(otp) is None):
        return False
    if now is None:
        now = int(time.time())
    if type(now) is not int or now <= 0:
        return False
    secret = _secret_for(operator, credential_path)
    if secret is None:
        return False
    current = now // 30
    matches = [
        step for step in (current - 1, current, current + 1)
        if step >= 0 and hmac.compare_digest(_totp(secret, step), otp)
    ]
    # Invalid codes are also persisted, so guessing is rate limited.
    target = Path(replay_path)
    if target.name != "operator-otp.sqlite3":
        raise OperatorAuthError("Unsafe replay file name")
    try:
        parent = target.parent.lstat()
        if (not stat.S_ISDIR(parent.st_mode) or stat.S_ISLNK(parent.st_mode)
                or parent.st_uid != os.geteuid()
                or stat.S_IMODE(parent.st_mode) & 0o077):
            raise OperatorAuthError("Replay store directory not private")
        flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(target, flags | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            fd = os.open(target, flags)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode)
                    or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) != 0o600
                    or info.st_nlink != 1):
                raise OperatorAuthError("Replay file not private")
        finally:
            os.close(fd)
        conn = sqlite3.connect(str(target), timeout=3)
        try:
            conn.execute("PRAGMA journal_mode=DELETE")
            conn.execute("PRAGMA synchronous=FULL")
            conn.execute("PRAGMA busy_timeout=3000")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS consumed_otp (
                    operator TEXT NOT NULL, time_step INTEGER NOT NULL,
                    consumed_at INTEGER NOT NULL,
                    PRIMARY KEY(operator, time_step)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS otp_attempt (
                    operator TEXT NOT NULL, occurred_at INTEGER NOT NULL
                )
            """)
            conn.commit()
            conn.execute("BEGIN IMMEDIATE")
            # At most five guesses per operator in any rolling five-minute
            # window. No provided HTTP header or client clock influences this.
            recent = conn.execute(
                "SELECT COUNT(*) FROM otp_attempt "
                "WHERE operator=? AND occurred_at > ?",
                (operator, now - 300),
            ).fetchone()[0]
            if recent >= 5:
                conn.rollback()
                return False
            conn.execute(
                "INSERT INTO otp_attempt(operator,occurred_at) VALUES (?,?)",
                (operator, now),
            )
            if not matches:
                conn.commit()
                return False
            # A matching adjacent step may be consumed only once.
            # Do not silently accept the same OTP at a different step.
            for step in matches:
                used = conn.execute(
                    "SELECT 1 FROM consumed_otp WHERE operator=? AND time_step=?",
                    (operator, step),
                ).fetchone()
                if used:
                    conn.commit()
                    return False
            for step in matches:
                conn.execute(
                    "INSERT INTO consumed_otp VALUES (?,?,?)",
                    (operator, step, now),
                )
            conn.commit()
            return True
        finally:
            conn.close()
    except OperatorAuthError:
        raise
    except (OSError, sqlite3.Error):
        raise OperatorAuthError("Operator replay protection unavailable") from None


__all__ = ("OperatorAuthError", "verify_and_consume_otp")
