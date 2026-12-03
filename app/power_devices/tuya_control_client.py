"""Unix-only IPC client for web initiated Tuya power actions."""
import json
import socket
import time

SOCKET_PATH="/run/openasicmanager-tuya-control/control.sock"


def request_tuya_switch(*, device, action, actor):
    payload=json.dumps({"device":device,"action":action,"actor":actor,"issued_at":int(time.time())},
                       separators=(",",":"),ensure_ascii=True).encode()+b"\n"
    if len(payload)>512:
        return {"decision":"BLOCKED","reason":"INVALID_REQUEST"}
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
            conn.settimeout(90)
            conn.connect(SOCKET_PATH)
            conn.sendall(payload)
            body=bytearray()
            while b"\n" not in body and len(body)<2048:
                fragment=conn.recv(2048-len(body))
                if not fragment:
                    break
                body.extend(fragment)
            if not body.endswith(b"\n") or body.count(b"\n")!=1:
                raise ValueError("Malformed IPC response")
            result=json.loads(body[:-1])
            if (type(result) is not dict or result.get("decision") not in
                    ("REPORTED_TARGET","ALREADY_SET","UNKNOWN","BLOCKED")):
                raise ValueError("Unexpected IPC response")
            return result
    except (OSError,ValueError,TypeError):
        return {"decision":"UNKNOWN","reason":"WORKER_UNAVAILABLE"}
