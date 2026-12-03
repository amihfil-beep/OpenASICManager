"""Single-command Tuya HTTPS sender, NOT connected to production.

The only way to construct the network sender is an explicit opt-in in
privileged Python code. No FastAPI route, web worker, timer or script imports
this class. Authorization, physical mapping, pre-send durable audit, and
recovery are separate mandatory prerequisites before wiring it to an
electrical executor. Never auto-retry a POST after timeout.
"""
import json
import re
from urllib import error as urlerror
from urllib import request as urlrequest

from power_devices.command_transport import (
    PowerTransportError,
    classify_command_ack,
)
from power_devices.tuya_cloud import ENDPOINTS


_COMMAND_PATH = re.compile(
    r"/v1\.0/iot-03/devices/[A-Za-z0-9_-]{6,128}/commands\Z"
)
_REQUIRED_HEADERS = frozenset((
    "client_id", "access_token", "t", "nonce", "sign_method",
    "sign", "Content-Type", "Accept",
))


def _validate_prepared(prepared):
    if type(prepared) is not dict or set(prepared) != {
        "path", "body", "headers"
    }:
        raise PowerTransportError("Invalid prepared command")
    path = prepared["path"]
    body = prepared["body"]
    headers = prepared["headers"]
    if type(path) is not str or _COMMAND_PATH.fullmatch(path) is None:
        raise PowerTransportError("Invalid Tuya command path")
    if type(body) is not bytes or len(body) > 1024:
        raise PowerTransportError("Invalid Tuya command bytes")
    try:
        payload = json.loads(body)
    except (UnicodeError, ValueError):
        raise PowerTransportError("Invalid Tuya command bytes") from None
    if (type(payload) is not dict or set(payload) != {"commands"}
            or type(payload["commands"]) is not list
            or len(payload["commands"]) != 1
            or type(payload["commands"][0]) is not dict
            or set(payload["commands"][0]) != {"code", "value"}
            or payload["commands"][0]["code"] != "switch"
            or type(payload["commands"][0]["value"]) is not bool):
        raise PowerTransportError("Invalid single-switch command")
    if type(headers) is not dict or set(headers) != _REQUIRED_HEADERS:
        raise PowerTransportError("Invalid Tuya command headers")
    for value in headers.values():
        if type(value) is not str or not value or len(value) > 512 or any(
            ord(char) < 33 or ord(char) > 126 for char in value
        ):
            raise PowerTransportError("Unsafe Tuya command headers")
    if (headers["sign_method"] != "HMAC-SHA256"
            or headers["Content-Type"] != "application/json"
            or headers["Accept"] != "application/json"
            or re.fullmatch(r"[A-F0-9]{64}", headers["sign"]) is None
            or re.fullmatch(r"[0-9]{13}", headers["t"]) is None):
        raise PowerTransportError("Invalid Tuya signing headers")
    return path, body, headers


class _NoRedirect(urlrequest.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise PowerTransportError("Tuya redirect denied")


class TuyaSingleCommandHTTPS:
    """Transport only, NEVER a permission grant or complete executor.

    Constructor is disabled by default; enabling it requires explicit
    privileged code changes. No production code currently constructs it.
    """

    def __init__(self, *, region, enable_transport=False, opener=None):
        if enable_transport is not True:
            raise PowerTransportError("Live Tuya transport not enabled")
        if type(region) is not str or region not in ENDPOINTS:
            raise PowerTransportError("Unrecognized Tuya region")
        if opener is not None and not callable(opener):
            raise PowerTransportError("Invalid network adapter")
        self._base = ENDPOINTS[region]
        self._open = opener or urlrequest.build_opener(_NoRedirect()).open

    def send_once(self, prepared):
        """One signed HTTPS POST, return ACK status only, NEVER physical success."""
        path, body, headers = _validate_prepared(prepared)
        req = urlrequest.Request(
            self._base + path,
            data=body,
            headers=headers,
            method="POST",
        )
        try:
            # One network attempt, explicitly no retries.
            with self._open(req, timeout=8) as response:
                raw = response.read(16385)
        except (urlerror.HTTPError, urlerror.URLError, TimeoutError, OSError):
            raise PowerTransportError("Tuya command outcome unknown") from None
        if type(raw) is not bytes or len(raw) > 16384:
            raise PowerTransportError("Tuya command outcome unknown")
        return classify_command_ack(raw)


__all__ = ("TuyaSingleCommandHTTPS",)
