"""Validated SY1 read-only electrical telemetry.

Units derive from the device's reported Standard Status Set. This module
never sends commands, reads Cloud tokens or proves physical contact state.
"""
from dataclasses import dataclass


class SY1StatusError(ValueError):
    """Unexpected or unsafe SY1 device status response."""


_SCALES = {
    "cur_current": (0, 100000, 1000),  # mA -> A
    "cur_power": (0, 999999, 10),      # W, scale=1 -> W
    "cur_voltage": (0, 5000, 10),      # V, scale=1 -> V
    "add_ele": (0, 9999999, 1000),    # scale=3, unspecified unit
}
_REQUIRED = frozenset(("switch", "cur_current", "cur_power", "cur_voltage"))
_RELEVANT = _REQUIRED | frozenset(("online_state", "fault", "add_ele"))
FAULT_CODES = ("ov_cr", "ov_vol", "ov_pwr", "ls_cr", "ls_vol", "ls_pow")


@dataclass(frozen=True)
class SY1Telemetry:
    relay_reported: str
    online_reported: bool | None
    current_a: float
    power_w: float
    voltage_v: float
    energy_untyped: float | None
    fault_bitmap: int | None
    active_faults: tuple[str, ...]
    physical_contact_verified: bool = False


def normalize_sy1_status(rows):
    """Return bounded telemetry only when essential DPs are unambiguous.

    add_ele scale=3 is converted mathematically, but not assigned a
    kWh unit because its Tuya specification leaves the unit empty.
    """
    if type(rows) is not list or not 1 <= len(rows) <= 128:
        raise SY1StatusError("Invalid status row count")
    indexed = {}
    for entry in rows:
        if type(entry) is not dict:
            raise SY1StatusError("Invalid status row")
        code = entry.get("code")
        if type(code) is not str:
            raise SY1StatusError("Invalid status code")
        if code not in _RELEVANT:
            continue
        if code in indexed:
            raise SY1StatusError("Duplicate status code")
        indexed[code] = entry.get("value")
    if not _REQUIRED.issubset(indexed):
        raise SY1StatusError("Missing essential electrical status")
    if type(indexed["switch"]) is not bool:
        raise SY1StatusError("Relay state must be Boolean")
    readings = {}
    for code, (minimum, maximum, divisor) in _SCALES.items():
        raw = indexed.get(code)
        if code == "add_ele" and raw is None:
            readings[code] = None
            continue
        if type(raw) is not int or not minimum <= raw <= maximum:
            raise SY1StatusError("Invalid electrical reading")
        readings[code] = raw / divisor
    reported_online = indexed.get("online_state")
    if reported_online is not None and reported_online not in ("online", "offline"):
        raise SY1StatusError("Invalid connectivity flag")
    bitmap = indexed.get("fault")
    if bitmap is not None and (type(bitmap) is not int or not 0 <= bitmap <= 63):
        raise SY1StatusError("Invalid fault bitmap")
    return SY1Telemetry(
        relay_reported="ON" if indexed["switch"] else "OFF",
        online_reported=(
            None if reported_online is None else reported_online == "online"
        ),
        current_a=readings["cur_current"],
        power_w=readings["cur_power"],
        voltage_v=readings["cur_voltage"],
        energy_untyped=readings["add_ele"],
        fault_bitmap=bitmap,
        active_faults=(
            tuple(code for bit, code in enumerate(FAULT_CODES) if bitmap & (1 << bit))
            if bitmap is not None else ()
        ),
    )


__all__ = ("SY1StatusError", "SY1Telemetry", "normalize_sy1_status", "FAULT_CODES")
