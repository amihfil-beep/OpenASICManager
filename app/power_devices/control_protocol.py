"""Tuya switching request wire format: OFFLINE ONLY.

No socket, urllib request, CLI, queue, route or device control.
A valid Tuya signature is *not* authorization to switch electricity.
This module is a pure signing/serialization utility for a FUTURE
root-isolated worker with independent authorization and physical gates.
"""

import hashlib
import hmac
import json
import re

from power_devices.tuya_cloud import validate_device_id

_COMMAND_PATH_PREFIX = "/v1.0/iot-03/devices/"
_COMMAND_PATH_SUFFIX = "/commands"
_NONCE_RE = re.compile(r"[A-Za-z0-9_-]{12,128}\Z")


def encode_boolean_switch_command(desired_on):
    """Produce canonical UTF-8 bytes for exactly ONE Boolean switch command.

    Never accept arbitrary DP codes, strings, multi-command bodies, device
    IDs, or caller-provided JSON.
    """
    if type(desired_on) is not bool:
        raise ValueError("Switch target must be an explicit Boolean")
    return json.dumps(
        {"commands": [{"code": "switch", "value": desired_on}]},
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=False,
    ).encode("utf-8")


def command_path(device_id):
    """Known Tuya endpoint; no user-controlled query or URL schemes."""
    return _COMMAND_PATH_PREFIX + validate_device_id(device_id) + _COMMAND_PATH_SUFFIX


def sign_boolean_switch_post(
    access_id, access_secret, access_token,
    device_id, desired_on, timestamp_ms, nonce,
):
    """Return HMAC hex digest for the strictly canonical single-switch POST.

    This performs *no* HTTP request. Tuya POST signatures hash the EXACT
    UTF-8 bytes subsequently sent on the wire (unlike GET's empty body).
    """
    if any(not isinstance(value, str) or not value for value in (
        access_id, access_secret, access_token,
    )):
        raise ValueError("Missing authenticated Tuya signing material")

    if (not isinstance(timestamp_ms, str) or
            not re.fullmatch(r"[0-9]{13}", timestamp_ms)):
        raise ValueError("Invalid Tuya request timestamp")
    if not isinstance(nonce, str) or not _NONCE_RE.fullmatch(nonce):
        raise ValueError("Invalid Tuya request nonce")

    path = command_path(device_id)
    body = encode_boolean_switch_command(desired_on)
    digest = hashlib.sha256(body).hexdigest()
    string_to_sign = "POST\n" + digest + "\n\n" + path
    payload = (
        access_id + access_token + timestamp_ms + nonce + string_to_sign
    ).encode("utf-8")
    return hmac.new(
        access_secret.encode("utf-8"),
        payload,
        hashlib.sha256,
    ).hexdigest().upper()


__all__ = (
    "encode_boolean_switch_command",
    "command_path",
    "sign_boolean_switch_post",
)
