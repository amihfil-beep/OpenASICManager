"""GET-only feasibility check for ONE numbered Tuya farm circuit.

No write endpoints, no device switch commands, no database writes.
A positive capability check is NOT permission or physical mapping approval.
"""

from power_devices.tuya_cloud import TuyaCloudError
from power_devices.tuya_fleet import (
    discover_project_devices,
    select_farm_devices,
)
from power_devices.cache import _farm_number


def evaluate_one_breaker(cloud, label):
    """Check only the nominated farm switch, never outside-farm devices."""
    # Strictly parse 1.1..1.30; unknown devices never become command targets.
    _farm_number(label)

    token = cloud.get_token()
    inventory = discover_project_devices(cloud, token=token)
    farm, missing = select_farm_devices(inventory)

    selected = next((row for row in farm if row["name"] == label), None)
    if selected is None:
        raise TuyaCloudError("Selected farm device is missing from inventory")
    if selected["cloud_online"] is not True:
        raise TuyaCloudError("Selected device is not currently ONLINE")

    status = cloud.get_device_status(selected["id"], token=token)
    functions = cloud.get_device_functions(selected["id"], token=token)

    switch_values = [
        row["value"] for row in status
        if row["code"] == "switch" and row["type"] == "boolean"
    ]
    if len(switch_values) != 1:
        raise TuyaCloudError("Unique Boolean switch status is unavailable")

    bool_functions = [
        row for row in functions
        if row["code"] == "switch" and row["boolean"] is True
    ]
    # A Boolean status may be read-only; require explicit Boolean function.
    has_boolean_switch = len(bool_functions) == 1

    return {
        "device": label,
        "project_total": len(inventory),
        "excluded_count": len(inventory) - len(farm),
        "farm_found": len(farm),
        "missing_farm_names": missing,
        "cloud_online": True,
        "relay_reported": "ON" if switch_values[0] else "OFF",
        "boolean_switch_command_declared": has_boolean_switch,
        "physical_mapping_verified": False,
        "electrical_command_sent": False,
        "control_enabled": False,
        "next_step": "REQUIRES_PHYSICAL_MAPPING_AND_ADMIN_AUTH",
    }
