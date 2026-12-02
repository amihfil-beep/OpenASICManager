"""Sanitized read-only Tuya power snapshot for the web process.

The web app reads a local cache only. It never authenticates to Tuya, opens a
socket to a breaker, stores credentials or issues electrical commands.
"""
import json
import math
import os
from pathlib import Path
import re
import stat
import time

FARM_COUNT = 30
MAX_CACHE_BYTES = 65536
FARM_NAME = re.compile(r"1\.([1-9]|[12][0-9]|30)\Z")
ALLOWED_STATES = frozenset(("ON", "OFF", "UNKNOWN"))
DEVICE_FIELDS = frozenset((
    "name", "cloud_online", "relay_reported", "voltage_v",
    "current_a", "power_w", "status_read_ok", "control_available",
))
TOP_FIELDS = frozenset((
    "schema", "generated_at", "missing_farm_names", "devices",
    "excluded_count", "project_total", "mode",
))


class PowerCacheError(ValueError):
    """Generic validation error; never include contents of untrusted data."""


def _farm_number(name):
    if not isinstance(name, str):
        raise PowerCacheError("Invalid farm device name")
    match = FARM_NAME.fullmatch(name)
    if not match:
        raise PowerCacheError("Unexpected device outside farm")
    return int(match.group(1))


def _metric(value, limit):
    if value is None:
        return None
    if type(value) not in (int, float):
        raise PowerCacheError("Invalid cached measurement")
    if not math.isfinite(value) or value < 0 or value > limit:
        raise PowerCacheError("Cached measurement outside safe display range")
    return value


def _device_row(source):
    if not isinstance(source, dict) or set(source) != DEVICE_FIELDS:
        raise PowerCacheError("Invalid cached device fields")
    name = source["name"]
    _farm_number(name)
    state = source["relay_reported"]
    if not isinstance(state, str) or state not in ALLOWED_STATES:
        raise PowerCacheError("Invalid relay status")
    online = source["cloud_online"]
    if online is not None and type(online) is not bool:
        raise PowerCacheError("Invalid online value")
    if type(source["status_read_ok"]) is not bool:
        raise PowerCacheError("Invalid device read status")
    if source["control_available"] is not False:
        raise PowerCacheError("Power controls must be disabled")
    voltage = _metric(source["voltage_v"], 600)
    current = _metric(source["current_a"], 250)
    power = _metric(source["power_w"], 100000)

    if online is not True or not source["status_read_ok"]:
        if state != "UNKNOWN" or any(
            x is not None for x in (voltage, current, power)
        ):
            raise PowerCacheError("Offline device cannot assert power status")

    return {
        "name": name,
        "cloud_online": online,
        "relay_reported": state,
        "voltage_v": voltage,
        "current_a": current,
        "power_w": power,
        "status_read_ok": source["status_read_ok"],
        "control_available": False,
    }


def validate_cache_document(raw):
    """Reject keys that could expose Tuya IDs, tokens, local keys or commands."""
    if not isinstance(raw, dict) or set(raw) != TOP_FIELDS:
        raise PowerCacheError("Unexpected cache document fields")
    if type(raw["schema"]) is not int or raw["schema"] != 1 or raw["mode"] != "read_only":
        raise PowerCacheError("Unsupported power snapshot version")
    generated = raw["generated_at"]
    if type(generated) is not int or generated <= 0:
        raise PowerCacheError("Invalid snapshot timestamp")
    project_total = raw["project_total"]
    excluded_count = raw["excluded_count"]
    if (type(project_total) is not int or not 0 <= project_total <= 200
            or type(excluded_count) is not int or not 0 <= excluded_count <= project_total):
        raise PowerCacheError("Invalid project inventory counts")
    devices = raw["devices"]
    if not isinstance(devices, list) or len(devices) > FARM_COUNT:
        raise PowerCacheError("Invalid number of farm devices")
    cleaned = [_device_row(row) for row in devices]
    numbers = [_farm_number(item["name"]) for item in cleaned]
    if len(set(numbers)) != len(numbers):
        raise PowerCacheError("Duplicate farm breaker label")
    if project_total < len(cleaned) or excluded_count != project_total - len(cleaned):
        raise PowerCacheError("Inconsistent project inventory count")
    missing = raw["missing_farm_names"]
    if not isinstance(missing, list):
        raise PowerCacheError("Invalid missing device list")
    expected = [
        f"1.{number}" for number in range(1, FARM_COUNT + 1)
        if number not in numbers
    ]
    if missing != expected:
        raise PowerCacheError("Inconsistent missing farm devices")
    cleaned.sort(key=lambda row: _farm_number(row["name"]))
    return {
        "schema": 1,
        "mode": "read_only",
        "generated_at": generated,
        "project_total": project_total,
        "excluded_count": excluded_count,
        "missing_farm_names": expected,
        "devices": cleaned,
    }


def make_cache_document(snapshot, *, timestamp=None):
    """Build strict whitelist from the successful one-shot Cloud scan."""
    if timestamp is None:
        timestamp = int(time.time())
    source_devices = snapshot["devices"]
    devices = []
    for row in source_devices:
        devices.append({
            "name": row["name"],
            "cloud_online": row["cloud_online"],
            "relay_reported": row["relay_reported"],
            "voltage_v": row["voltage_v"],
            "current_a": row["current_a"],
            "power_w": row["power_w"],
            "status_read_ok": row["status_read_ok"],
            "control_available": False,
        })
    return validate_cache_document({
        "schema": 1,
        "generated_at": timestamp,
        "mode": "read_only",
        "project_total": snapshot["project_total"],
        "excluded_count": snapshot["excluded_count"],
        "missing_farm_names": snapshot["missing_farm_names"],
        "devices": devices,
    })


def _secure_read(path):
    """No symlinks, no world-readable cache, bounded regular file."""
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise PowerCacheError("Not a regular cache file")
        if info.st_mode & 0o007:
            raise PowerCacheError("Power cache must not be world-accessible")
        if info.st_size > MAX_CACHE_BYTES:
            raise PowerCacheError("Power cache exceeds size limit")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            contents = handle.read(MAX_CACHE_BYTES + 1)
        if len(contents) > MAX_CACHE_BYTES:
            raise PowerCacheError("Power cache exceeds size limit")
    finally:
        os.close(fd)
    return contents


def read_cached_power(path, *, max_age=1200, now=None):
    """Return sanitized cache and freshness; expired values become UNKNOWN."""
    if now is None:
        now = int(time.time())
    if not 60 <= max_age <= 21600:
        raise PowerCacheError("Invalid maximum cache age")
    contents = _secure_read(Path(path))
    if contents is None:
        return {
            "enabled": True,
            "mode": "read_only",
            "control_available": False,
            "source": "tuya_cloud_cache",
            "cache_status": "unavailable",
            "generated_at": None,
            "age_seconds": None,
            "expected_count": FARM_COUNT,
            "count": 0,
            "project_total": None,
            "excluded_count": None,
            "missing_farm_names": [],
            "devices": [],
        }
    try:
        document = validate_cache_document(
            json.loads(contents.decode("utf-8"))
        )
    except (UnicodeError, json.JSONDecodeError):
        raise PowerCacheError("Malformed power cache") from None
    age = now - document["generated_at"]
    stale = age < -60 or age > max_age
    devices = []
    for item in document["devices"]:
        row = dict(item)
        if stale:
            row.update({
                "cloud_online": None,
                "relay_reported": "UNKNOWN",
                "voltage_v": None,
                "current_a": None,
                "power_w": None,
                "status_read_ok": False,
            })
        devices.append(row)
    return {
        "enabled": True,
        "mode": "read_only",
        "control_available": False,
        "source": "tuya_cloud_cache",
        "cache_status": "stale" if stale else "fresh",
        "generated_at": document["generated_at"],
        "age_seconds": max(0, age),
        "expected_count": FARM_COUNT,
        "count": len(devices),
        "project_total": document["project_total"],
        "excluded_count": document["excluded_count"],
        "missing_farm_names": document["missing_farm_names"],
        "devices": devices,
    }
