#!/usr/bin/env python3
"""Read-only preflight for breaker 1.1 and miner IP 192.168.1.81.

This utility never talks to Tuya Cloud, never calls a power worker and does
not change ASIC jobs or SQLite data. The local cache may be stale and is
NEVER suitable for power authorization.
"""
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from power_devices.cache import read_cached_power
from power_devices.miner_link_diagnostic import (
    MinerMappingError, inspect_miner_by_ip,
)


ASIC_IP = "192.168.1.81"
BREAKER_NAME = "1.1"
DATABASE = "/var/lib/openasicmanager/openasicmanager.db"
CACHE = "/var/cache/openasicmanager/tuya-power.json"


def preflight(*, db_path=DATABASE, cache_path=CACHE, now=None):
    if now is None:
        now = int(time.time())
    result = {
        "mode": "READ_ONLY_NO_ELECTRICAL_CONTROL",
        "breaker": BREAKER_NAME,
        "asic_ip": ASIC_IP,
        "miner": None,
        "miner_lookup_status": "UNAVAILABLE",
        "cloud_snapshot": None,
        "cloud_snapshot_status": "UNAVAILABLE",
        "electrical_command_sent": False,
        "power_control_permitted": False,
    }
    try:
        miner = inspect_miner_by_ip(db_path, ASIC_IP)
        result["miner_lookup_status"] = "FOUND"
        result["miner"] = {
            "id": miner["miner_id"],
            "name": miner["name"],
            "ip": miner["ip"],
            "enabled": miner["enabled"],
            "last_state": miner["last_state"],
            "last_seen": miner["last_seen"],
            "active_job_count": miner["active_job_count"],
            "active_job_ids": miner["active_job_ids"],
        }
    except (MinerMappingError, OSError):
        result["miner_lookup_status"] = "UNAVAILABLE_OR_AMBIGUOUS"
    try:
        cache = read_cached_power(cache_path, now=now, max_age=1200)
        rows = [r for r in cache["devices"] if r["name"] == BREAKER_NAME]
        if len(rows) == 1:
            row = rows[0]
            result["cloud_snapshot_status"] = cache["cache_status"]
            result["cloud_snapshot"] = {
                "relay_reported": row["relay_reported"],
                "cloud_online": row["cloud_online"],
                "voltage_v": row["voltage_v"],
                "current_a": row["current_a"],
                "power_w": row["power_w"],
                "status_read_ok": row["status_read_ok"],
                "age_seconds": cache["age_seconds"],
                "control_available": False,
            }
        else:
            result["cloud_snapshot_status"] = "BREAKER_NOT_IN_CACHE"
    except (OSError, ValueError):
        result["cloud_snapshot_status"] = "UNAVAILABLE"
    return result


def main():
    report = preflight()
    print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2))
    if report["miner_lookup_status"] != "FOUND":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
