"""Isolated Tuya command transport contract, UNWIRED AND DISABLED.

This module can build exactly one signed switch:Boolean POST and parse its
response through an injected transport. It never creates a network client,
loads secrets, connects to a web route or authorizes power switching.

A successful API response is not proof of electrical contact state.
"""
import json
import re

from power_devices.control_protocol import (
    command_path,
    encode_boolean_switch_command,
    sign_boolean_switch_post,
)


class PowerTransportError(RuntimeError):
    """Sanitized failure; do not expose credentials or device identifiers."""


def prepare_single_switch_post(
    *, access_id, access_secret, access_token, device_id,
    desired_on, timestamp_ms, nonce,
):
    """Construct exact request bytes and auth headers without sending them."""
    path = command_path(device_id)
    body = encode_boolean_switch_command(desired_on)
    signature = sign_boolean_switch_post(
        access_id, access_secret, access_token, device_id,
        desired_on, timestamp_ms, nonce,
    )
    return {
        "path": path,
        "body": body,
        "headers": {
            "client_id": access_id,
            "access_token": access_token,
            "t": timestamp_ms,
            "nonce": nonce,
            "sign_method": "HMAC-SHA256",
            "sign": signature,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    }


def classify_command_ack(raw):
    """Parse bounded response; acknowledgement never means confirmed OFF/ON."""
    if type(raw) is bytes:
        if len(raw) > 16384:
            raise PowerTransportError("Oversized Tuya acknowledgement")
        try:
            raw = json.loads(raw.decode("utf-8"))
        except (UnicodeError, ValueError):
            raise PowerTransportError("Invalid Tuya acknowledgement") from None
    if type(raw) is not dict:
        raise PowerTransportError("Invalid Tuya acknowledgement structure")
    if raw.get("success") is True and raw.get("result") is True:
        return "ACKNOWLEDGED_NOT_VERIFIED"
    if raw.get("success") is False or raw.get("result") is False:
        return "REJECTED"
    return "UNKNOWN"


def interpret_switch_readback(status_rows, desired_on):
    """Strictly recognize one Boolean switch state, never infer contact state."""
    if type(desired_on) is not bool or not isinstance(status_rows, list):
        return "UNKNOWN"
    switch_rows = [
        row for row in status_rows
        if type(row) is dict and row.get("code") == "switch"
    ]
    if len(switch_rows) != 1:
        return "UNKNOWN"
    value = switch_rows[0].get("value")
    if type(value) is not bool:
        return "UNKNOWN"
    return "REPORTED_TARGET" if value is desired_on else "REPORTED_MISMATCH"


class DisabledTuyaCommandTransport:
    """Production-safe default. No configuration can enable sending here."""

    def send_once(self, *args, **kwargs):
        raise PowerTransportError("Real Tuya electricity control disabled")


class InjectedTuyaCommandTransport:
    """Explicit test-only adapter; never constructed by production code.

    Only callable injected by a test runner; no built-in HTTP client.
    """
    def __init__(self, *, request_callable, test_mode=False):
        if test_mode is not True or not callable(request_callable):
            raise PowerTransportError("Test-only transport cannot be enabled")
        self._request = request_callable

    def send_once(self, prepared):
        if type(prepared) is not dict or set(prepared) != {
            "path", "body", "headers"
        }:
            raise PowerTransportError("Invalid prepared command")
        if not isinstance(prepared["path"], str) or not re.fullmatch(
            r"/v1\.0/iot-03/devices/[A-Za-z0-9_-]{6,128}/commands",
            prepared["path"],
        ):
            raise PowerTransportError("Unexpected Tuya command path")
        if type(prepared["body"]) is not bytes:
            raise PowerTransportError("Unexpected Tuya command payload")
        try:
            parsed = json.loads(prepared["body"])
        except (UnicodeError, ValueError):
            raise PowerTransportError("Unexpected Tuya command payload") from None
        if (type(parsed) is not dict or set(parsed) != {"commands"}
                or type(parsed["commands"]) is not list
                or len(parsed["commands"]) != 1
                or type(parsed["commands"][0]) is not dict
                or set(parsed["commands"][0]) != {"code", "value"}
                or parsed["commands"][0]["code"] != "switch"
                or type(parsed["commands"][0]["value"]) is not bool):
            raise PowerTransportError("Unexpected Tuya command payload")
        try:
            # One injected call only. Never retry a possibly executed command.
            response = self._request(
                prepared["path"], prepared["headers"], prepared["body"]
            )
        except Exception:
            raise PowerTransportError("Tuya command result unknown") from None
        return classify_command_ack(response)


__all__ = (
    "PowerTransportError",
    "prepare_single_switch_post",
    "classify_command_ack",
    "interpret_switch_readback",
    "DisabledTuyaCommandTransport",
    "InjectedTuyaCommandTransport",
)
