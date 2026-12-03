"""Verify one scoped HMAC approval and consume a nonce without dispatch.

This is a defense-in-depth contract for a future independently authenticated
authority; the operation remains NOT AUTHORIZED even if verification passes.
"""
from power_devices.approval_nonce.repository import (
    NonceLedgerError, consume_approval_nonce,
)
from power_devices.worker_approval import review_approval_proof


def verify_and_consume_approval(
    *, claims, signature_hex, verification_key, actor, device, action,
    now, path,
):
    """Check exact actor/device/action, verify signature and consume nonce.

    The verifier's HMAC key must be independent of the web process. A
    consumed nonce does not authorize dispatch or prove a human interaction.
    """
    review = review_approval_proof(
        claims=claims, signature_hex=signature_hex,
        verification_key=verification_key, actor=actor, device=device,
        action=action, now=now,
    )
    if not (review.signature_valid and review.scoped and review.fresh):
        raise NonceLedgerError("Approval proof invalid")
    result = consume_approval_nonce(
        nonce=claims["nonce"], actor=actor, device=device,
        action=action, expires_at=claims["expires_at"],
        now=now, proof_verified=True, path=path,
    )
    if not result["consumed"]:
        raise NonceLedgerError("Approval proof not consumed")
    return {
        "proof_verified": True,
        "nonce_consumed": True,
        "dispatchable": False,
        "power_authorized": False,
        "electrical_command_sent": False,
    }


__all__ = (
    "NonceLedgerError", "consume_approval_nonce",
    "verify_and_consume_approval",
)
