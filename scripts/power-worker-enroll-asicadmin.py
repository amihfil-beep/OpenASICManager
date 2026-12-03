#!/usr/bin/env python3
"""One-time interactive TOTP enrollment for the isolated Power Worker.

Run as root on the target server only after the openasicmanager-power
system account has been created. Does not start or enable any service.
"""
import base64
import json
import os
from pathlib import Path
import pwd
import secrets
import stat
import sys
from urllib.parse import quote


DIRECTORY = Path("/etc/openasicmanager-power")
TARGET = DIRECTORY / "operators.json"
OPERATOR = "asicadmin"
SERVICE_USER = "openasicmanager-power"


def enroll():
    if os.geteuid() != 0:
        raise RuntimeError("Run as root")
    if not sys.stdout.isatty():
        raise RuntimeError("A private interactive terminal is required")
    account = pwd.getpwnam(SERVICE_USER)
    os.umask(0o077)
    if not DIRECTORY.exists():
        DIRECTORY.mkdir(mode=0o700)
        os.chown(DIRECTORY, account.pw_uid, account.pw_gid)
    details = DIRECTORY.lstat()
    if (not stat.S_ISDIR(details.st_mode)
            or stat.S_ISLNK(details.st_mode)
            or details.st_uid != account.pw_uid
            or stat.S_IMODE(details.st_mode) != 0o700):
        raise RuntimeError("Unsafe credential directory")
    if TARGET.exists() or TARGET.is_symlink():
        raise RuntimeError("Operator credentials already exist; do not overwrite")
    secret = base64.b32encode(secrets.token_bytes(32)).decode("ascii").rstrip("=")
    document = json.dumps(
        {"operators": {OPERATOR: secret}},
        sort_keys=True, separators=(",", ":"),
    ).encode("ascii") + b"\n"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    flags |= getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(TARGET, flags, 0o600)
    try:
        os.fchown(fd, account.pw_uid, account.pw_gid)
        os.fchmod(fd, 0o600)
        written = os.write(fd, document)
        if written != len(document):
            raise RuntimeError("Incomplete credential write")
        os.fsync(fd)
    finally:
        os.close(fd)
    uri = (
        "otpauth://totp/"
        + quote("OpenASICManager:" + OPERATOR, safe="")
        + "?secret=" + secret
        + "&issuer=" + quote("OpenASICManager", safe="")
        + "&algorithm=SHA1&digits=6&period=30"
    )
    print("===== PRIVATE OPERATOR ENROLLMENT =====")
    print("Operator:", OPERATOR)
    print("Secret (show only once):", secret)
    print("Authenticator URI:", uri)
    print("TOTP is a second factor; electrical control remains DISABLED.")
    print("Never paste the secret or URI into chat, tickets, or logs.")


if __name__ == "__main__":
    try:
        enroll()
    except (OSError, KeyError, RuntimeError) as exc:
        print("Enrollment denied:", str(exc), file=sys.stderr)
        raise SystemExit(1)
