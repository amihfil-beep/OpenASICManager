"""Local read-only inventory; no secrets and no production DB migration."""

import json
from pathlib import Path

import config as app_config
from power_devices.catalog import normalize_catalog


MAX_CATALOG_BYTES = 65536


def list_power_devices():
    path = Path(app_config.POWER_DEVICES_CATALOG_PATH)
    if not path.exists():
        return []
    if path.is_symlink() or not path.is_file():
        raise ValueError("Invalid power device catalog")

    with path.open("rb") as stream:
        raw = stream.read(MAX_CATALOG_BYTES + 1)

    if len(raw) > MAX_CATALOG_BYTES:
        raise ValueError("Power device catalog too large")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid power device catalog format") from exc

    return normalize_catalog(data)


__all__ = ("list_power_devices",)
