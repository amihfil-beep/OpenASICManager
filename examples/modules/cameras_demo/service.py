#!/usr/bin/env python3
"""Minimal independent module process for SDK integration tests.

Demo only. This is NOT a camera driver: no manufacturer API, camera access
or credentials. The process does not import the OpenASICManager Core.
"""
import argparse
import json
import os
from pathlib import Path
import pwd
import socket
import stat
import struct
import sys


MODULE_ID = "cameras"
MAX_REQUEST_BYTES = 4096


def respond(conn, data):
    body=json.dumps(data,sort_keys=True,separators=(",",":")).encode("utf-8")
    response=(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
              +b"Content-Length: "+str(len(body)).encode("ascii")
              +b"\r\nConnection: close\r\n\r\n"+body)
    conn.sendall(response)


def serve_one(conn, *, trusted_uid):
    """Serve only one health GET from the known Core operating-system UID."""
    if not hasattr(socket,"SO_PEERCRED"):
        return
    try:
        _,uid,_=struct.unpack(
            "3i",conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
        if uid!=trusted_uid:
            return
        conn.settimeout(3)
        data=conn.recv(MAX_REQUEST_BYTES+1)
        if len(data)>MAX_REQUEST_BYTES:
            return
        lines=data.split(b"\r\n")
        if (not lines or lines[0]!=b"GET /internal/health HTTP/1.1"
                or b"Host: localhost" not in lines
                or b"\r\n\r\n" not in data):
            return
        respond(conn,{"module_id":MODULE_ID,"healthy":True})
    except (OSError,ValueError,struct.error):
        return


def serve(socket_path, *, trusted_uid):
    """Create one Unix socket owned by this service account."""
    path=Path(socket_path)
    if path.exists() or path.is_symlink():
        raise RuntimeError("Module socket already exists")
    if not path.parent.is_dir():
        raise RuntimeError("Missing module runtime directory")
    os.umask(0o077)
    listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    try:
        listener.bind(str(path))
        os.chmod(path,0o660)
        listener.listen(4)
        while True:
            conn,_=listener.accept()
            with conn:
                serve_one(conn,trusted_uid=trusted_uid)
    finally:
        listener.close()
        try:
            path.unlink()
        except OSError:
            pass


if __name__=="__main__":
    parser=argparse.ArgumentParser(description="OpenASICManager Module SDK demo")
    parser.add_argument("--socket",required=True)
    parser.add_argument("--trusted-uid",type=int,default=None)
    args=parser.parse_args()
    uid=(pwd.getpwnam("openasicmanager").pw_uid
         if args.trusted_uid is None else args.trusted_uid)
    if uid<1:
        parser.error("Trusted Core UID must be non-root")
    serve(args.socket,trusted_uid=uid)
