"""Dedicated single-action Tuya control daemon, independent of the web app.

Tuya credentials remain root-only. The web process can request only an ON/OFF
action for a named farm circuit; Tuya device IDs never cross the socket.
Durable UNKNOWN state stops automatic retries after network uncertainty.
"""
import json
import os
from pathlib import Path
import pwd
import re
import socket
import sqlite3
import stat
import struct
import sys
import time
import uuid

from power_devices.command_transport import (
    prepare_single_switch_post, PowerTransportError,
    interpret_switch_readback,
)
from power_devices.https_transport import TuyaSingleCommandHTTPS
from power_devices.tuya_cloud import ReadOnlyTuyaCloud, TuyaCloudError
from power_devices.tuya_fleet import discover_project_devices, select_farm_devices

SOCKET_PATH = "/run/openasicmanager-tuya-control/control.sock"
DB_PATH = "/var/lib/openasicmanager-tuya-control/operations.sqlite3"
CREDENTIALS_PATH = "/etc/openasicmanager/tuya-cloud.json"
CIRCUIT = re.compile(r"1\.(?:[1-9]|[12][0-9]|30)\Z")


class ControlFailure(RuntimeError):
    """Sanitized operator-visible failure."""


def validate_request(message):
    if (type(message) is not dict or set(message) != {"device", "action", "actor", "issued_at"}
            or type(message["device"]) is not str
            or CIRCUIT.fullmatch(message["device"]) is None
            or message["action"] not in ("ON", "OFF")
            or type(message["action"]) is not str
            or message["actor"] != "asicadmin"
            or type(message["issued_at"]) is not int
            or not 0 <= int(time.time()) - message["issued_at"] <= 15):
        raise ControlFailure("INVALID_REQUEST")
    return message["device"], message["action"]


def _credentials():
    path = Path(CREDENTIALS_PATH)
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0
            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
            or path.is_symlink() or info.st_size > 8192):
        raise ControlFailure("CREDENTIALS_UNAVAILABLE")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if type(raw) is not dict or set(raw) != {"region", "client_id", "client_secret"}:
        raise ControlFailure("CREDENTIALS_UNAVAILABLE")
    return raw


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
            if self.state(label) != "UNKNOWN":
                raise ControlFailure("NOT_UNKNOWN")
            self.db.execute("UPDATE circuit SET status='CLEAN',updated_at=? WHERE label=?",
                            (int(time.time()),label))
            self.db.execute("INSERT INTO event(circuit,action,phase,request_id,ts) VALUES(?,?,?,?,?)",
                            (label,"MANUAL","MANUAL_RECONCILED",uuid.uuid4().hex,int(time.time())))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise


def _switch_state(cloud, device_id, token):
    rows = cloud.get_device_status(device_id, token=token)
    values = [row["value"] for row in rows if row["code"] == "switch"]
    if len(values) != 1 or type(values[0]) is not bool:
        raise ControlFailure("RELAY_STATE_UNKNOWN")
    return values[0]


def execute_action(message, *, journal, cloud=None, sender=None, sleep=time.sleep):
    """At most one live POST; caller must authenticate Unix peer first."""
    label, action = validate_request(message)
    if journal.state(label) != "CLEAN":
        raise ControlFailure("MANUAL_RECONCILIATION_REQUIRED")
    if cloud is None:
        creds = _credentials()
        cloud = ReadOnlyTuyaCloud(creds["region"], creds["client_id"], creds["client_secret"])
    else:
        creds = None
    token = cloud.get_token()
    inventory = discover_project_devices(cloud, token=token)
    farm, _ = select_farm_devices(inventory)
    matches = [item for item in farm if item["name"] == label]
    if len(matches) != 1 or matches[0]["cloud_online"] is not True:
        raise ControlFailure("CIRCUIT_NOT_ONLINE")
    device_id = matches[0]["id"]
    funcs = cloud.get_device_functions(device_id, token=token)
    if not any(item["code"] == "switch" and item["boolean"] is True for item in funcs):
        raise ControlFailure("SWITCH_UNSUPPORTED")
    before = _switch_state(cloud, device_id, token)
    target = action == "ON"
    if before is target:
        return {"decision":"ALREADY_SET","device":label,"action":action,
                "relay_reported":action,"electrical_command_sent":False}
    request_id = uuid.uuid4().hex
    if sender is None:
        sender = TuyaSingleCommandHTTPS(region=creds["region"], enable_transport=True)
    # Prepare and obtain short-lived token BEFORE committing SEND_STARTED.
    if creds is None:
        prepared = {"path": "/v1.0/iot-03/devices/" + device_id + "/commands",
                    "body": json.dumps({"commands":[{"code":"switch","value":target}]}).encode(),
                    "headers": {}}
    else:
        prepared = prepare_single_switch_post(
            access_id=creds["client_id"], access_secret=creds["client_secret"],
            access_token=token, device_id=device_id, desired_on=target,
            timestamp_ms=str(int(time.time()*1000)), nonce=uuid.uuid4().hex,
        )
    journal.begin(label,action,request_id)
    try:
        ack = sender.send_once(prepared)
        if ack != "ACKNOWLEDGED_NOT_VERIFIED":
            journal.finish(label,action,request_id,False)
            return {"decision":"UNKNOWN","device":label,"action":action,
                    "relay_reported":"UNKNOWN","electrical_command_sent":None}
        matched = False
        for attempt in range(5):
            if attempt:
                sleep(2)
            try:
                fresh = cloud.get_token()
                reported = _switch_state(cloud,device_id,fresh)
                if reported is target:
                    matched = True
                    break
            except (TuyaCloudError, ControlFailure, ValueError, OSError):
                continue
        journal.finish(label,action,request_id,matched)
        return {"decision":"REPORTED_TARGET" if matched else "UNKNOWN",
                "device":label,"action":action,
                "relay_reported":action if matched else "UNKNOWN",
                "electrical_command_sent":True}
    except Exception:
        # Never blindly retry the command. SEND_STARTED persists on any crash.
        try:
            journal.finish(label,action,request_id,False)
        except Exception:
            pass
        raise ControlFailure("RESULT_UNKNOWN_MANUAL_CHECK_REQUIRED") from None


def _respond(connection, response):
    connection.sendall(json.dumps(response,separators=(",",":"),ensure_ascii=True).encode()+b"\n")


def serve():
    if os.geteuid() != 0 or not hasattr(socket,"SO_PEERCRED"):
        raise SystemExit("Tuya control must run under restricted root systemd service")
    expected = pwd.getpwnam("openasicmanager").pw_uid
    directory = Path(SOCKET_PATH).parent
    if directory.is_symlink() or directory.lstat().st_uid != 0:
        raise SystemExit("Untrusted socket directory")
    if Path(SOCKET_PATH).exists():
        raise SystemExit("Socket already exists")
    journal = CircuitJournal()
    listener = socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    listener.bind(SOCKET_PATH)
    os.chmod(SOCKET_PATH,0o660)
    listener.listen(8)
    while True:
        conn,_ = listener.accept()
        with conn:
            conn.settimeout(90)
            try:
                pid, uid, gid = struct.unpack("3i",conn.getsockopt(
                    socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i")))
                if uid != expected:
                    raise ControlFailure("UNAUTHORIZED_PEER")
                chunks = bytearray()
                while len(chunks) <= 512 and b"\n" not in chunks:
                    piece = conn.recv(513 - len(chunks))
                    if not piece:
                        break
                    chunks.extend(piece)
                raw = bytes(chunks)
                if len(raw) > 512 or raw.count(b"\n") != 1 or not raw.endswith(b"\n"):
                    raise ControlFailure("INVALID_MESSAGE")
                message = json.loads(raw[:-1])
                result = execute_action(message,journal=journal)
                _respond(conn,result)
            except ControlFailure as exc:
                _respond(conn,{"decision":"BLOCKED","reason":str(exc)})
            except Exception:
                try:
                    _respond(conn,{"decision":"BLOCKED","reason":"CONTROL_UNAVAILABLE"})
                except OSError:
                    pass


if __name__ == "__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--clear-unknown" and os.geteuid()==0:
        journal=CircuitJournal()
        journal.release_after_manual_check(sys.argv[2])
        print("Manual reconciliation recorded for",sys.argv[2])
    elif len(sys.argv)==1:
        serve()
    else:
        raise SystemExit("Usage: worker_tuya_control [--clear-unknown 1.N]")
