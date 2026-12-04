"""Power Control official module compatibility gate (M4).

Existing 0.11.2 users continue on LEGACY mode without registry dependency.
MODULE mode is an explicit opt-in migration, requires the enabled signed
module record plus admin grants, and never silently falls back to LEGACY.

This adapter never sends any Tuya commands. The existing root-owned worker
and UNKNOWN journal remain the only actual switching implementation.
"""
import config as app_config
from power_devices.module_registry.repository import registered_power_scopes
from module_sdk.health_transport import ModuleHealthError, probe_module_health
from module_sdk.supervisor import ModuleRuntimeError, inspect_service


POWER_ID = "org.openasicmanager.power"
POWER_SLUG = "power"
POWER_READ = "power.circuits.read"
POWER_SWITCH = "power.circuits.switch"
SUPPORTED_MODES = frozenset({"legacy", "module", "off"})


def power_mode():
    value=getattr(app_config, "POWER_MODULE_MODE", "legacy")
    if type(value) is not str or value not in SUPPORTED_MODES:
        return "off"
    return value




def power_access(scope):
    """Return bool; power API checks additional operator identity separately."""
    mode=power_mode()
    if mode=="off" or not app_config.POWER_DEVICES_ENABLED:
        return False
    if mode=="legacy":
        return scope in (POWER_READ,POWER_SWITCH)
    if mode=="module":
        scopes=registered_power_scopes()
        return scopes is not None and scope in scopes
    return False


def module_service_ready():
    """Require a separately provisioned and authenticated module service.

    Runtime database state alone never authorizes physical switching.
    The existing legacy path does not depend on a module service.
    """
    try:
        snapshot = inspect_service(POWER_SLUG)
        if not snapshot.runtime_eligible or not snapshot.active:
            return False
        return probe_module_health(POWER_SLUG) is True
    except (ModuleRuntimeError, ModuleHealthError, OSError, ValueError):
        return False



def power_control_ready():
    """Control is disabled without both module grants and existing worker flag."""
    return (
        power_access(POWER_SWITCH)
        and app_config.POWER_TUYA_CONTROL_ENABLED is True
        and (power_mode() == "legacy" or (
             getattr(app_config, "POWER_MODULE_DISPATCH_APPROVED", False) is True
             and module_service_ready()
        ))
    )
