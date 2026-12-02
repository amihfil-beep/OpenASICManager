"""Facade for durable offline simulation lifecycle events."""
from power_devices.audit_store.repository import append_simulation_event

__all__ = ("append_simulation_event",)
