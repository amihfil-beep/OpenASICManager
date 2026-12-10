"""Opt-in dry-run Power module daemon; NO manufacturer/network backend.

This is a test-only service sample. It blocks every new ON/OFF command.
It MUST NOT be installed on production or enabled as a live Power controller.
"""
import argparse
import os
import pwd
import signal
import socket
import stat
from pathlib import Path

from module_sdk.power_service import serve_connection
from module_sdk.power_storage.repository import PowerJournal


def run_dry_run(*, socket_path, journal_path, core_user):
    """Single-threaded server: stop accepts on shutdown; finish current request."""
    if os.geteuid() == 0:
        raise RuntimeError("Power module must never run as root")
    core_account = pwd.getpwnam(core_user)
    core_uid = core_account.pw_uid
    core_gid = core_account.pw_gid
    if core_uid < 1:
        raise RuntimeError("Invalid Core service account")
    path = Path(socket_path)
    parent = path.parent
    info = parent.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_gid != core_gid
            or stat.S_IMODE(info.st_mode) != 0o2710
            or path.exists() or path.is_symlink()):
        raise RuntimeError("Unsafe runtime directory or existing socket")
    journal = PowerJournal(journal_path)
    journal.initialize()
    stopping = False

    def request_shutdown(_signal, _frame):
        nonlocal stopping
        stopping = True

    previous_term = signal.signal(signal.SIGTERM, request_shutdown)
    previous_int = signal.signal(signal.SIGINT, request_shutdown)
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            server.bind(str(path))
            os.chmod(path, 0o660)
            if path.stat().st_gid != core_gid:
                raise RuntimeError("Module socket group mismatch")
            server.listen(4)
            server.settimeout(0.5)
            while not stopping:
                try:
                    client, _ = server.accept()
                except socket.timeout:
                    continue
                with client:
                    try:
                        serve_connection(client, journal=journal,
                                         expected_core_uid=core_uid)
                    except (ValueError, OSError):
                        # No automatic retry or change to physical state.
                        continue
    finally:
        signal.signal(signal.SIGTERM, previous_term)
        signal.signal(signal.SIGINT, previous_int)
        try:
            if path.is_socket():
                path.unlink()
        except OSError:
            pass


def main():
    parser = argparse.ArgumentParser(description="Power dry-run module (no actuation)")
    parser.add_argument("--socket", required=True)
    parser.add_argument("--journal", required=True)
    parser.add_argument("--core-user", required=True)
    args = parser.parse_args()
    run_dry_run(socket_path=args.socket, journal_path=args.journal,
                core_user=args.core_user)


if __name__ == "__main__":
    main()
