"""M4e offline manufacturer simulator, deliberately not wired to dispatch.

It models a circuit state without network, subprocess, import of Tuya APIs
or physical actuation. It is not a manufacturer adapter implementation.
"""
from module_sdk.power_storage.repository import (
    validate_request, PowerLedgerError,
)


class OfflineCircuitSimulator:
    """Explicit test-only state machine; not used by Power IPC service."""

    def __init__(self, *, initial=None):
        self.states = dict(initial or {})
        self.events = []
        self.seen = {}

    def apply_offline(self, request):
        req = validate_request(request)
        request_id = req["request_id"]
        from module_sdk.power_storage.repository import fingerprint
        identity = fingerprint(req)
        if request_id in self.seen:
            prior_hash, result = self.seen[request_id]
            if prior_hash != identity:
                raise PowerLedgerError("Offline UUID reused with different payload")
            return dict(result)
        previous = self.states.get(req["device"], "UNKNOWN")
        target = req["action"]
        decision = "ALREADY_SET" if previous == target else "REPORTED_TARGET"
        self.states[req["device"]] = target
        result = {
            "request_id": request_id, "circuit": req["device"],
            "previous": previous, "target": target,
            "decision": decision, "simulation_only": True,
            "physical_command_sent": False,
        }
        self.seen[request_id] = (identity, dict(result))
        self.events.append(dict(result))
        return result
