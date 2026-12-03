"""Fail-closed HTTP boundary review for future electrical control.

This is NOT administrator authentication. X-Remote-User cannot be trusted
until the deployed Nginx boundary, header overwrite rules and local-only
upstream are inspected. No HTTP request may authorize Tuya execution.
"""
from dataclasses import dataclass
import ipaddress
from urllib.parse import urlsplit


@dataclass(frozen=True)
class BoundaryReview:
    decision: str
    reason_codes: tuple[str, ...]
    claimed_actor: str | None
    authorized: bool = False
    electrical_command_sent: bool = False


def review_power_http_boundary(
    *, peer_ip, host, origin, content_type, claimed_username,
    public_domain, proxy_boundary_verified=False,
):
    """Assess request properties, never grant electrical permission.

    Origin/Host are CSRF guards, not authentication. Loopback and a claimed
    username also do not establish trusted proxy identity. Setting the
    evidence flag in tests cannot override the absent authentication proof.
    """
    reasons = []
    try:
        addr = ipaddress.ip_address(peer_ip)
        local_peer = addr.is_loopback
    except (ValueError, TypeError):
        local_peer = False
    if not local_peer:
        reasons.append("UNTRUSTED_REQUEST_PEER")

    if (type(public_domain) is not str
            or not public_domain
            or any(c in public_domain for c in "/:@?# \\")
            or public_domain.lower() != public_domain):
        reasons.append("PUBLIC_DOMAIN_NOT_CONFIGURED")
        expected_origin = None
    else:
        expected_origin = "https://" + public_domain

    if type(host) is not str or host.lower() != public_domain:
        reasons.append("UNTRUSTED_HOST")

    try:
        parsed = urlsplit(origin)
        valid_origin = (
            type(origin) is str and expected_origin is not None
            and origin == expected_origin
            and parsed.scheme == "https"
            and parsed.hostname == public_domain
            and parsed.port is None
            and not parsed.path and not parsed.query and not parsed.fragment
            and not parsed.username and not parsed.password
        )
    except (TypeError, ValueError):
        valid_origin = False
    if not valid_origin:
        reasons.append("CROSS_ORIGIN_REQUEST_DENIED")

    if (type(content_type) is not str
            or content_type.split(";", 1)[0].strip().lower() != "application/json"):
        reasons.append("CONTENT_TYPE_REJECTED")

    actor = None
    if type(claimed_username) is str and claimed_username == "asicadmin":
        actor = "WEB:asicadmin"
    else:
        reasons.append("ADMIN_IDENTITY_NOT_VERIFIED")

    if proxy_boundary_verified is not True:
        reasons.append("NGINX_IDENTITY_BOUNDARY_UNVERIFIED")

    # A proxy-verified flag is not an authentication credential. This review
    # cannot authorize switching or override the physical-control interlocks.
    reasons.append("POWER_DISPATCH_DISABLED")
    return BoundaryReview(
        decision="BLOCKED",
        reason_codes=tuple(reasons),
        claimed_actor=actor,
    )


__all__ = ("BoundaryReview", "review_power_http_boundary")
