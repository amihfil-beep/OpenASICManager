"""Power-control audit facade. Persistence stays in repository module."""

from power_devices.audit_store.repository import (
    PowerAuditError,
    record_control_review,
)

__all__ = ("PowerAuditError", "record_control_review")
