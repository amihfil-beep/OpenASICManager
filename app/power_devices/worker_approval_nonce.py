"""Approval nonce facade: durable replay protection does not enable switching."""
from power_devices.approval_nonce.repository import (
    NonceLedgerError, consume_approval_nonce,
)

__all__ = ("NonceLedgerError", "consume_approval_nonce")
