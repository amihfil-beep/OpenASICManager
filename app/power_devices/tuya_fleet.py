"""Read-only, secret-free Cloud inventory and telemetry for a small power fleet.

Tuya project list responses may include localKey, UUID, geolocation and other
sensitive fields. Never return or print a raw device record. This module
contains no write methods and never infers power from TCP or ICMP results.
"""

import re
import time
from urllib.parse import urlencode

from power_devices.tuya_cloud import TuyaCloudError, validate_device_id


PROJECT_DEVICE_LIST = "/v2.0/cloud/thing/device"
MAX_DEVICES = 200
PAGE_SIZE = 20
MAX_SNAPSHOT_DEVICES = 64
PER_DEVICE_INTERVAL_SECONDS = 0.15
FARM_BREAKER_COUNT = 30
_FARM_NAME_RE = re.compile(r"1\.([1-9]|[12][0-9]|30)\Z")
_DISPLAY_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_REQUIRED_ELECTRIC = frozenset({"switch", "cur_voltage", "cur_current", "cur_power"})


def safe_label(value, *, limit=80):
    if not isinstance(value, str):
        return "Unnamed"
    value = _DISPLAY_RE.sub(" ", value).strip()
    value = " ".join(value.split())
    return value[:limit] if value else "Unnamed"


def _safe_code(value):
    return value if isinstance(value, str) and re.fullmatch(
        r"[A-Za-z0-9_-]{1,80}", value
    ) else None


def normalize_device_record(record):
    """Whitelist ONLY fields needed for inventory. Drops localKey et al."""
    if not isinstance(record, dict):
        raise TuyaCloudError("Invalid cloud device inventory record")
    try:
        device_id = validate_device_id(record.get("id"))
    except ValueError:
        raise TuyaCloudError("Invalid cloud device identifier") from None
    product_id = _safe_code(record.get("productId"))
    cloud_online = record.get("isOnline")
    if type(cloud_online) is not bool:
        cloud_online = None
    return {
        "id": device_id,  # private in memory; NEVER printed by CLI
        "name": safe_label(record.get("customName") or record.get("name")),
        "product_id": product_id,
        "category": _safe_code(record.get("category")),
        "cloud_online": cloud_online,
    }


def discover_project_devices(cloud, *, token=None):
    """GET-only cursor-pagination; fail closed if an incomplete set is possible."""
    if token is None:
        token = cloud.get_token()
    last_id = None
    seen = set()
    devices = []
    for _ in range(MAX_DEVICES // PAGE_SIZE):
        query = {"page_size": PAGE_SIZE}
        if last_id is not None:
            query["last_id"] = last_id
        # Tuya signs the URL with query keys sorted alphabetically.
        # Page 2 must be ?last_id=...&page_size=20, not the reverse.
        # Use the same canonical URL for signing and transmission.
        path = PROJECT_DEVICE_LIST + "?" + urlencode(sorted(query.items()))
        records = cloud._get(path, token=token)
        if not isinstance(records, list) or len(records) > PAGE_SIZE:
            raise TuyaCloudError("Unexpected project device page format")
        if not records:
            return devices
        for record in records:
            row = normalize_device_record(record)
            if row["id"] in seen:
                raise TuyaCloudError("Repeated device in cloud pagination")
            seen.add(row["id"])
            devices.append(row)
        if len(records) < PAGE_SIZE:
            return devices
        last_id = devices[-1]["id"]
    raise TuyaCloudError(
        "Device list exceeded 200 items; refusing partial discovery"
    )


def _status_map(status):
    if not isinstance(status, list):
        return {}
    result = {}
    for row in status:
        if not isinstance(row, dict):
            continue
        code = row.get("code")
        if _safe_code(code) is not None:
            result[code] = row.get("value")
    return result


def _physical_value(raw, code, unit, scales):
    spec = scales.get(code)
    if not isinstance(spec, dict) or spec.get("unit") != unit:
        return None
    scale = spec.get("scale")
    if type(scale) is not int or not 0 <= scale <= 9:
        return None
    if type(raw) not in (int, float):
        return None
    value = raw / (10 ** scale)
    if not 0 <= value < 1_000_000:
        return None
    return round(value, 4)


def normalized_breaker_status(status, specification, cloud_online):
    """Interpret only this product's authenticated device specification."""
    raw = _status_map(status)
    schema = {
        row["code"]: row for row in specification
        if isinstance(row, dict) and _safe_code(row.get("code"))
    }
    candidate = _REQUIRED_ELECTRIC.issubset(raw)
    relay_raw = raw.get("switch")
    if cloud_online is True and type(relay_raw) is bool:
        relay_reported = "ON" if relay_raw else "OFF"
    else:
        relay_reported = "UNKNOWN"

    return {
        "breaker_candidate": candidate,
        "cloud_online": cloud_online,
        # Cloud may return cached datapoints; do not treat as physical proof.
        "relay_reported": relay_reported,
        "voltage_v": _physical_value(raw.get("cur_voltage"), "cur_voltage", "V", schema)
            if cloud_online is True else None,
        "current_a": (
            round(_physical_value(raw.get("cur_current"), "cur_current", "mA", schema) / 1000, 6)
            if cloud_online is True and _physical_value(
                raw.get("cur_current"), "cur_current", "mA", schema
            ) is not None else None
        ),
        "power_w": _physical_value(raw.get("cur_power"), "cur_power", "W", schema)
            if cloud_online is True else None,
        "fault_raw": raw.get("fault") if type(raw.get("fault")) is int else None,
        "energy_kwh": None,  # add_ele does NOT identify lifetime kWh
        "control_available": False,
    }


def select_farm_devices(inventory):
    """Select explicit farm labels 1.1..1.30, irrespective of Cloud ordering.

    Other Tuya devices belong to other locations and must never be polled
    by the farm-only client. Missing labels stay missing, not switched off.
    """
    if not isinstance(inventory, list):
        raise ValueError("Invalid Tuya inventory for farm selection")
    numbered = {}
    for device in inventory:
        if not isinstance(device, dict):
            raise ValueError("Invalid device metadata")
        name = device.get("name")
        match = _FARM_NAME_RE.fullmatch(name) if isinstance(name, str) else None
        if not match:
            continue
        number = int(match.group(1))
        if number in numbered:
            raise TuyaCloudError("Duplicate farm breaker label; review Smart Life names")
        numbered[number] = device

    chosen = [numbered[number] for number in sorted(numbered)]
    missing = [
        f"1.{number}" for number in range(1, FARM_BREAKER_COUNT + 1)
        if number not in numbered
    ]
    return chosen, missing


def _read_device_snapshot(cloud, devices, token, interval_seconds):
    """Read only explicitly selected device IDs, never unrelated devices."""
    if len(devices) > MAX_SNAPSHOT_DEVICES:
        raise TuyaCloudError("Too many cloud devices for one-shot scan")
    if not devices:
        return []

    statuses = {}
    unavailable = set()
    for i, device in enumerate(devices):
        if i:
            time.sleep(interval_seconds)
        try:
            statuses[device["id"]] = cloud.get_device_status(
                device["id"], token=token,
            )
        except TuyaCloudError as exc:
            # Authentication/signing failures are systemic, not device OFF.
            if any(marker in str(exc) for marker in (
                "code 1004", "code 1010", "code 1011", "code 1012",
            )):
                raise
            statuses[device["id"]] = []
            unavailable.add(device["id"])

    # Obtain one schema for each distinct product. If unavailable, all
    # physical units remain UNKNOWN; never assume another model's scale.
    specs = {}
    for device in devices:
        product_id = device["product_id"]
        key = product_id or device["id"]
        if key in specs:
            continue
        try:
            specs[key] = cloud.get_device_specification(
                device["id"], token=token,
            )
        except TuyaCloudError:
            specs[key] = []

    results = []
    for item in devices:
        key = item["product_id"] or item["id"]
        reading = normalized_breaker_status(
            statuses.get(item["id"], []),
            specs[key],
            item["cloud_online"],
        )
        results.append({
            # No device IDs in external reporting.
            "name": item["name"],
            "category": item["category"],
            "product_group": key if item["product_id"] else None,
            "status_read_ok": item["id"] not in unavailable,
            **reading,
        })
    return results



def read_project_power_snapshot(cloud, *, interval_seconds=PER_DEVICE_INTERVAL_SECONDS):
    """One-shot GET-only snapshot of ALL project devices (diagnostics only).

    This legacy diagnostic intentionally preserves its previous interface.
    The dedicated farm CLI must use read_farm_power_snapshot instead.
    """
    if not 0 <= interval_seconds <= 1:
        raise ValueError("Invalid polling interval")
    token = cloud.get_token()
    devices = discover_project_devices(cloud, token=token)
    return _read_device_snapshot(cloud, devices, token, interval_seconds)


def read_farm_power_snapshot(cloud, *, interval_seconds=PER_DEVICE_INTERVAL_SECONDS):
    """Read ONLY 1.1..1.30 farm devices; report absent numbers separately."""
    if not 0 <= interval_seconds <= 1:
        raise ValueError("Invalid polling interval")
    token = cloud.get_token()
    inventory = discover_project_devices(cloud, token=token)
    farm, missing = select_farm_devices(inventory)
    rows = _read_device_snapshot(cloud, farm, token, interval_seconds)
    return {
        "project_total": len(inventory),
        "excluded_count": len(inventory) - len(farm),
        "missing_farm_names": missing,
        "devices": rows,
    }
