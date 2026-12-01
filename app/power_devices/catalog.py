"""Validation of a local inventory of power distribution devices.

No device commands, keys or cloud credentials are accepted in this catalog.
Physical switching requires a later reviewed driver and safety acceptance.
"""

import ipaddress
import re


ALLOWED_TRANSPORTS = frozenset(
    ("unverified", "tuya_lan", "tuya_cloud")
)
DEVICE_FIELDS = frozenset(
    ("id", "name", "model", "ip", "transport", "asic_names")
)
PRIVATE_NETWORKS = (
    ipaddress.IPv4Network("10.0.0.0/8"),
    ipaddress.IPv4Network("172.16.0.0/12"),
    ipaddress.IPv4Network("192.168.0.0/16"),
)


def _string(value, field, limit=120, required=False):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    result = value.strip()
    if len(result) > limit or (required and not result):
        raise ValueError(f"Invalid {field} length")
    if any(ord(char) < 32 or ord(char) == 127 for char in result):
        raise ValueError(f"Invalid {field} characters")
    return result


def _address(value):
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError("IP address must be a string")
    try:
        address = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError as exc:
        raise ValueError("Invalid IPv4 address") from exc
    if not any(address in network for network in PRIVATE_NETWORKS):
        raise ValueError("Power device IP must be RFC1918 IPv4")
    if address.is_multicast or address.is_unspecified:
        raise ValueError("Invalid local device address")
    return str(address)


def normalize_catalog(data):
    """Return sanitized public metadata; never infer actual relay state."""
    if not isinstance(data, dict) or set(data) != {"devices"}:
        raise ValueError("Catalog must contain only devices")
    raw = data["devices"]
    if not isinstance(raw, list) or len(raw) > 64:
        raise ValueError("Catalog devices must be a list with <=64 entries")

    result = []
    identifiers = set()
    for entry in raw:
        if not isinstance(entry, dict):
            raise ValueError("Device entry must be an object")
        unknown = set(entry) - DEVICE_FIELDS
        if unknown:
            raise ValueError(
                "Unsupported device metadata fields: "
                + ", ".join(sorted(unknown))
            )
        identifier = _string(entry.get("id"), "id", 64, required=True)
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", identifier):
            raise ValueError("Device id must be ASCII alphanumeric")
        if identifier in identifiers:
            raise ValueError("Duplicate power device id")
        identifiers.add(identifier)

        transport = _string(
            entry.get("transport", "unverified"), "transport", 20,
            required=True,
        ).lower()
        if transport not in ALLOWED_TRANSPORTS:
            raise ValueError("Unsupported power device transport")

        device_ip = _address(entry.get("ip"))
        if transport == "tuya_lan" and device_ip is None:
            raise ValueError("Local Tuya device requires an IP address")

        raw_miners = entry.get("asic_names", [])
        if not isinstance(raw_miners, list) or len(raw_miners) > 64:
            raise ValueError("asic_names must be a list")
        miners = []
        for miner_name in raw_miners:
            miner = _string(
                miner_name, "asic name", 80, required=True
            )
            if miner not in miners:
                miners.append(miner)

        result.append({
            "id": identifier,
            "name": _string(
                entry.get("name"), "name", 120, required=True
            ),
            "model": _string(entry.get("model", ""), "model", 120),
            "ip": device_ip,
            "transport": transport,
            "asic_names": miners,
            # No real Tuya status is known until authenticated integration.
            "status": "UNVERIFIED",
            "voltage_v": None,
            "current_a": None,
            "power_w": None,
            "energy_kwh": None,
            "control_available": False,
        })

    return result


__all__ = ("normalize_catalog", "ALLOWED_TRANSPORTS")
