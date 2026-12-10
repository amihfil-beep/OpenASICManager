"""M4d/5 simulated activation + health + fallback decision, no systemctl.

The only accepted adapter is a locally defined in-memory test double.
It cannot start a real system service, import package code, or send commands.
"""
from module_sdk.power_storage.activation_simulation.repository import (
    PowerSimulationLedger,
)
from module_sdk.power_storage.version_selection.repository import (
    VersionSelectionLedger,
)


class SimulatedActivationError(ValueError):
    """Refused simulated activation or unsuccessful simulation."""


class MemoryPowerService:
    """Deterministic fake unit, deliberately no subprocess/network APIs."""

    def __init__(self, *, health_ok=True, start_ok=True, stop_ok=True):
        self.health_ok = health_ok
        self.start_ok = start_ok
        self.stop_ok = stop_ok
        self.running = False
        self.events = []

    def start(self):
        self.events.append("FAKE_START")
        if not self.start_ok:
            raise SimulatedActivationError("Injected fake start failure")
        self.running = True

    def health(self):
        self.events.append("FAKE_HEALTH")
        return self.running and self.health_ok is True

    def stop(self):
        self.events.append("FAKE_STOP")
        if not self.stop_ok:
            raise SimulatedActivationError("Injected fake stop failure")
        self.running = False


def simulate_power_activation(*, operation_id, selection_db, simulation_db,
                              adapter, operator):
    """Reserve durable attempt before *any* fake action; never auto-retry.

    A passed simulation does not modify module_runtime, version selection,
    systemd, active code, package permissions or POWER_MODULE_DISPATCH_APPROVED.
    """
    if operator != "asicadmin":
        raise SimulatedActivationError("Administrator approval required")
    if type(adapter) is not MemoryPowerService:
        raise SimulatedActivationError("Only in-memory test service supported")
    record = VersionSelectionLedger(selection_db).get("power")
    if (record is None or record["operation_id"] != operation_id
            or record["operator"] != operator or record["state"] != "STAGED"):
        raise SimulatedActivationError("No matching staged version request")
    journal = PowerSimulationLedger(simulation_db)
    journal.initialize()
    journal.begin(operation_id=operation_id, slug="power",
                  candidate_digest=record["candidate_digest"])
    try:
        adapter.start()
        if adapter.health() is not True:
            raise SimulatedActivationError("Fake health not ready")
    except Exception:
        try:
            adapter.stop()
        except Exception:
            pass  # The outcome remains uncertain even if the fake stops.
        journal.finish(operation_id=operation_id, passed=False)
        return {
            "operation_id": operation_id,
            "state": "RECOVERY_REQUIRED",
            "service_action": "SIMULATED_ONLY",
            "health_verified": False,
            "actual_version_changed": False,
            "hardware_dispatch": False,
            "events": tuple(adapter.events),
        }
    journal.finish(operation_id=operation_id, passed=True)
    return {
        "operation_id": operation_id,
        "state": "PASSED",
        "service_action": "SIMULATED_ONLY",
        "health_verified": True,
        "actual_version_changed": False,
        "hardware_dispatch": False,
        "events": tuple(adapter.events),
    }
