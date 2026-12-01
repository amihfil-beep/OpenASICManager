#!/usr/bin/env python3
"""Read one Tuya Cloud device status safely.

This is a non-production diagnostic:
- Secrets are supplied interactively and are not written to disk.
- Only OAuth token acquisition and a single GET status call occur.
- Never print device details, local_key, raw API errors or credentials.
- No electrical relay commands or API POST actions.
"""

import getpass
import logging
import re
import sys


TUYA_ENDPOINTS = {
    "central-europe": "https://openapi.tuyaeu.com",
    "western-europe": "https://openapi-weaz.tuyaeu.com",
    "western-america": "https://openapi.tuyaus.com",
    "eastern-america": "https://openapi-ueaz.tuyaus.com",
    "china": "https://openapi.tuyacn.com",
    "india": "https://openapi.tuyain.com",
    "singapore": "https://openapi-sg.iotbing.com",
}

DEVICE_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
DP_CODE_PATTERN = re.compile(r"[A-Za-z0-9_]{1,64}\Z")
API_CODE_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,50}\Z")


class TuyaProbeError(Exception):
    """Sanitized operator-facing error."""


def validate_device_id(value):
    if not isinstance(value, str) or not DEVICE_ID_PATTERN.fullmatch(value):
        raise TuyaProbeError("Invalid Device ID format")
    return value


def safe_error_code(response):
    code = response.get("code") if isinstance(response, dict) else None
    rendered = str(code)
    return rendered if API_CODE_PATTERN.fullmatch(rendered) else "UNKNOWN"


def sanitize_data_points(items):
    if not isinstance(items, list):
        raise TuyaProbeError("Unexpected status format")

    result = []
    for item in items[:128]:
        if not isinstance(item, dict):
            continue
        code = item.get("code")
        value = item.get("value")
        if not isinstance(code, str) or not DP_CODE_PATTERN.fullmatch(code):
            continue
        if type(value) is bool or type(value) is int or type(value) is float:
            result.append((code, value))
        elif isinstance(value, str) and len(value) <= 128 and all(
            32 <= ord(ch) < 127 for ch in value
        ):
            result.append((code, value))
        else:
            result.append((code, "[non-scalar/long value omitted]"))
    return result


def read_status(api_factory, region, access_id, access_secret, device_id):
    """Read-only Tuya API call; make no physical control assumptions."""
    if region not in TUYA_ENDPOINTS:
        raise TuyaProbeError("Unsupported data center")
    if not isinstance(access_id, str) or not access_id.strip():
        raise TuyaProbeError("Client ID is missing")
    if not isinstance(access_secret, str) or not access_secret.strip():
        raise TuyaProbeError("Client Secret is missing")
    device_id = validate_device_id(device_id)
    client = api_factory(
        TUYA_ENDPOINTS[region], access_id.strip(), access_secret.strip()
    )
    try:
        # Official Tuya SDK retrieves OAuth token via its internal API.
        token_response = client.connect()
        if (
            isinstance(token_response, dict)
            and token_response.get("success") is False
        ):
            raise TuyaProbeError(
                "Authentication failed, Tuya code: "
                + safe_error_code(token_response)
            )

        response = client.get(
            "/v1.0/iot-03/devices/" + device_id + "/status"
        )
    except TuyaProbeError:
        raise
    except Exception as exc:
        # Never disclose SDK exception text, URLs, request headers or secrets.
        raise TuyaProbeError(
            "Tuya request failed (" + type(exc).__name__ + ")"
        ) from None

    if not isinstance(response, dict) or response.get("success") is not True:
        raise TuyaProbeError(
            "Tuya API rejected status request, code: "
            + safe_error_code(response)
        )
    return sanitize_data_points(response.get("result"))


def main():
    print("===== OPENASICMANAGER / TUYA CLOUD READ-ONLY PROBE =====")
    print("No relay switching. No secrets saved.")
    print()
    print("Available Tuya data centers:")
    for name in TUYA_ENDPOINTS:
        print(" - " + name)
    print()

    region = input("Data center (exact name above): ").strip().lower()
    access_id = getpass.getpass("Tuya Client ID (hidden): ")
    access_secret = getpass.getpass("Tuya Client Secret (hidden): ")
    device_id = input("Tuya Device ID (All Devices): ").strip()

    try:
        from tuya_connector import TUYA_LOGGER, TuyaOpenAPI
    except ImportError:
        print("ERROR: Install tuya-connector-python in isolated venv.")
        return 2

    # SDK debug output may contain token/device details. Disable it.
    TUYA_LOGGER.setLevel(logging.CRITICAL)

    try:
        rows = read_status(
            TuyaOpenAPI, region, access_id, access_secret, device_id
        )
    except TuyaProbeError as exc:
        print("ERROR: " + str(exc))
        return 2

    print()
    print("===== AUTHENTICATED TUYA STATUS: SUCCESS =====")
    print("Data center:", region)
    print("Returned datapoints:", len(rows))
    print("Raw values, units and scales are NOT yet verified.")
    for code, value in rows:
        print(f"  {code:<35} {value}")
    print()
    print("No electrical control API used.")
    print("No secrets written to disk.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
