"""Worker-side validation of an externally issued single-action approval.

A syntactically valid HMAC proof is NOT electrical authorization. This module
does not issue proofs, load signing material, consume nonce state, connect to
HTTP or dispatch power. It is an offline contract for a future independent
human-approval authority, subject to security review.
"""
import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import re


LABEL = re.compile(r"1\.(?:[1-9]|[12][0-9]|30)\Z")
NONCE = re.compile(r"[a-f0-9]{32}\Z")
ACTOR = re.compile(r"[a-zA-Z0-9._@-]{1,64}\Z")
MAX_LIFETIME_SECONDS = 60


@dataclass(frozen=True)
class ApprovalProofReview:
    signature_valid: bool
    scoped: bool
    fresh: bool
    decision: str = "NOT_AUTHORIZED"
    dispatchable: bool = False
    electrical_command_sent: bool = False


def canonical_claims(*, actor, device, action, nonce, issued_at, expires_at):
    """Deterministic canonical encoding for an independent signer to implement."""
    if (type(actor) is not str or ACTOR.fullmatch(actor) is None
            or type(device) is not str or LABEL.fullmatch(device) is None
            or type(action) is not str or action not in ("ON", "OFF")
            or type(nonce) is not str or NONCE.fullmatch(nonce) is None
            or type(issued_at) is not int or type(expires_at) is not int):
        raise ValueError("Invalid approval claims")
    if issued_at < 1 or expires_at <= issued_at:
        raise ValueError("Invalid approval validity")
    return json.dumps({
        "action": action,
        "actor": actor,
        "device": device,
        "expires_at": expires_at,
        "issued_at": issued_at,
        "nonce": nonce,
        "purpose": "openasicmanager-power-single-action-v1",
    }, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def review_approval_proof(
    *, claims, signature_hex, verification_key, actor, device, action, now,
):
    """Verify a scope and short lifetime, but never authorize a command.

    The verifier must run only in the isolated worker with its own key.
    A future approval authority must independently authenticate the human
    and transaction and durably consume the signed nonce (not done here).
    """
    denied = ApprovalProofReview(False, False, False)
    if type(claims) is not dict or set(claims) != {
        "action", "actor", "device", "expires_at", "issued_at",
        "nonce", "purpose",
    }:
        return denied
    if claims.get("purpose") != "openasicmanager-power-single-action-v1":
        return denied
    if (type(signature_hex) is not str
            or re.fullmatch(r"[a-f0-9]{64}", signature_hex) is None
            or type(verification_key) is not bytes
            or len(verification_key) < 32
            or type(now) is not int or now < 1):
        return denied
    try:
        canonical = canonical_claims(
            actor=claims["actor"], device=claims["device"],
            action=claims["action"], nonce=claims["nonce"],
            issued_at=claims["issued_at"], expires_at=claims["expires_at"],
        )
    except (ValueError, KeyError, TypeError):
        return denied
    expected = hmac.new(verification_key, canonical, hashlib.sha256).hexdigest()
    valid = hmac.compare_digest(expected, signature_hex)
    scoped = (
        type(actor) is str and type(device) is str and type(action) is str
        and claims["actor"] == actor and claims["device"] == device
        and claims["action"] == action
    )
    lifetime = claims["expires_at"] - claims["issued_at"]
    fresh = (
        0 < lifetime <= MAX_LIFETIME_SECONDS
        and claims["issued_at"] <= now < claims["expires_at"]
    )
    return ApprovalProofReview(valid, scoped, fresh)


__all__ = ("ApprovalProofReview", "canonical_claims", "review_approval_proof")
