"""Power inventory and deny-only control-intent API (no electrical executor)."""

import json
import re

import config as app_config
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from power_devices.tuya_control_client import request_tuya_switch

from power_devices.cache import read_cached_power, PowerCacheError
from power_devices.repository import list_power_devices
from power_devices.http_trust import review_power_http_boundary
from power_devices.ipc_client import power_worker_deny_probe, power_worker_operator_probe
from ui.power_devices import power_devices_html


def create_power_devices_router():
    router = APIRouter()

    def require_enabled():
        if not app_config.POWER_DEVICES_ENABLED:
            raise HTTPException(status_code=404, detail="Not found")

    @router.get("/power")
    def power_page():
        require_enabled()
        return Response(
            content=power_devices_html(),
            media_type="text/html; charset=utf-8",
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.get("/api/power/devices")
    def power_inventory():
        require_enabled()
        if app_config.POWER_DEVICES_CACHE_ENABLED:
            # NEVER call Tuya from HTTP request handlers. The separate
            # root-only collector writes a sanitized local file.
            try:
                document = read_cached_power(
                    app_config.POWER_DEVICES_CACHE_PATH,
                    max_age=app_config.POWER_DEVICES_CACHE_MAX_AGE_SECONDS,
                )
                document["control_available"] = (
                    app_config.POWER_TUYA_CONTROL_ENABLED
                    and document["cache_status"] == "fresh"
                )
                for item in document["devices"]:
                    item["control_available"] = (
                        document["control_available"]
                        and item["status_read_ok"]
                        and item["cloud_online"] is True
                        and item["relay_reported"] in ("ON","OFF")
                    )
                return JSONResponse(
                    content=document,
                    headers={
                        "Cache-Control": "no-store",
                        "X-Content-Type-Options": "nosniff",
                    },
                )
            except (OSError, ValueError, PowerCacheError):
                raise HTTPException(
                    status_code=503,
                    detail="Power snapshot is unavailable",
                ) from None

        try:
            devices = list_power_devices()
        except (OSError, ValueError):
            # Do not expose server paths or device secrets.
            raise HTTPException(
                status_code=503,
                detail="Power inventory configuration is unavailable",
            ) from None

        return {
            "enabled": True,
            "mode": "read_only",
            "control_available": False,
            "count": len(devices),
            "devices": devices,
        }

    @router.post("/api/power/control/preview")
    async def power_control_preview(request: Request):
        """Strict one-circuit input gate. ALWAYS deny; no command or queue."""
        require_enabled()
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(status_code=415, detail="JSON required")
        # This endpoint never authorizes or executes power switching.
        # X-Remote-User is only an audit hint elsewhere, not proof of auth.
        if request.headers.get("content-length", "").isdigit() and int(
            request.headers["content-length"]
        ) > 2048:
            raise HTTPException(status_code=413, detail="Request too large")
        body = await request.body()
        if len(body) > 2048:
            raise HTTPException(status_code=413, detail="Request too large")
        try:
            proposal = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(status_code=400, detail="Invalid JSON") from None
        if not isinstance(proposal, dict) or set(proposal) != {
            "device", "action", "confirmation"
        }:
            raise HTTPException(status_code=400, detail="Invalid request fields")
        label = proposal["device"]
        action = proposal["action"]
        confirmation = proposal["confirmation"]
        if (type(label) is not str
                or re.fullmatch(r"1\.(?:[1-9]|[12][0-9]|30)", label) is None
                or type(action) is not str or action not in ("ON", "OFF")
                or type(confirmation) is not str
                or confirmation != (
                    ("ВКЛЮЧИТЬ" if action == "ON" else "ОТКЛЮЧИТЬ")
                    + " ПИТАНИЕ " + label
                )):
            raise HTTPException(status_code=400, detail="Invalid circuit confirmation")
        # Identity, Host and Origin are assessed for diagnostics, but never
        # elevate authorization. No Tuya sender or privileged worker is used.
        peer = getattr(request, "client", None)
        boundary = review_power_http_boundary(
            peer_ip=getattr(peer, "host", None),
            host=request.headers.get("host", ""),
            origin=request.headers.get("origin", ""),
            content_type=request.headers.get("content-type", ""),
            claimed_username=request.headers.get("x-remote-user", ""),
            public_domain=app_config.PUBLIC_DOMAIN,
        )
        worker_status = "NOT_CHECKED"
        # This optional IPC is only a deny-only diagnostic. It NEVER turns
        # header identity into power authorization. Invalid HTTP boundary
        # requests are not forwarded to the worker.
        expected_reasons = {
            "NGINX_IDENTITY_BOUNDARY_UNVERIFIED", "POWER_DISPATCH_DISABLED"
        }
        if (
            app_config.POWER_WORKER_DENY_PROBE_ENABLED
            and set(boundary.reason_codes).issubset(expected_reasons)
        ):
            worker_status = power_worker_deny_probe(proposal)
        return JSONResponse(
            status_code=423,
            content={
                "worker_status": worker_status,
                "boundary_decision": boundary.decision,
                "boundary_reason_codes": list(boundary.reason_codes),
                "decision": "BLOCKED",
                "device": label,
                "action": action,
                "reason_codes": ["POWER_DISPATCH_DISABLED"],
                "audit_persisted": False,
                "electrical_command_sent": False,
                "control_enabled": False,
            },
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    @router.post("/api/power/control/verify-operator")
    async def verify_power_operator(request: Request):
        """Second-factor preview only. Always 423; never dispatch."""
        require_enabled()
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(status_code=415, detail="JSON required")
        if (request.headers.get("content-length", "").isdigit()
                and int(request.headers["content-length"]) > 2048):
            raise HTTPException(status_code=413, detail="Request too large")
        body = await request.body()
        if len(body) > 2048:
            raise HTTPException(status_code=413, detail="Request too large")
        try:
            item = json.loads(body)
        except (ValueError, UnicodeError):
            raise HTTPException(status_code=400, detail="Invalid JSON") from None
        if type(item) is not dict or set(item) != {
            "device", "action", "confirmation", "otp",
        }:
            raise HTTPException(status_code=400, detail="Invalid fields")
        label, action, confirm, otp = (
            item["device"], item["action"], item["confirmation"], item["otp"],
        )
        if (type(label) is not str
                or re.fullmatch(r"1\.(?:[1-9]|[12][0-9]|30)", label) is None
                or type(action) is not str or action not in ("ON", "OFF")
                or type(confirm) is not str
                or confirm != (
                    ("ВКЛЮЧИТЬ" if action == "ON" else "ОТКЛЮЧИТЬ")
                    + " ПИТАНИЕ " + label
                ) or type(otp) is not str
                or re.fullmatch(r"[0-9]{6}", otp) is None):
            raise HTTPException(status_code=400, detail="Invalid confirmation")
        peer = getattr(request, "client", None)
        actor = request.headers.get("x-remote-user", "")
        boundary = review_power_http_boundary(
            peer_ip=getattr(peer, "host", None),
            host=request.headers.get("host", ""),
            origin=request.headers.get("origin", ""),
            content_type=request.headers.get("content-type", ""),
            claimed_username=actor,
            public_domain=app_config.PUBLIC_DOMAIN,
        )
        diagnostic = "NOT_CHECKED"
        if (app_config.POWER_WORKER_TOTP_PREVIEW_ENABLED
                and set(boundary.reason_codes).issubset({
                    "NGINX_IDENTITY_BOUNDARY_UNVERIFIED",
                    "POWER_DISPATCH_DISABLED",
                })):
            # Full operator permissions are worker owned. Actor header is a
            # consistency hint only, not a credential. Never log the OTP.
            diagnostic = power_worker_operator_probe(
                {"device": label, "action": action, "confirmation": confirm},
                operator=actor, otp=otp,
            )
        return JSONResponse(
            status_code=423,
            content={
                "decision": "BLOCKED",
                "verification_status": diagnostic,
                "control_enabled": False,
                "electrical_command_sent": False,
            },
            headers={"Cache-Control": "no-store",
                     "X-Content-Type-Options": "nosniff"},
        )

    @router.post("/api/power/control/execute")
    async def execute_power_control(request: Request):
        """One user-initiated ON/OFF, no OTP or automatic retry."""
        require_enabled()
        if not app_config.POWER_TUYA_CONTROL_ENABLED:
            raise HTTPException(status_code=503, detail="Control service not enabled")
        if (getattr(request.client, "host", None) not in ("127.0.0.1", "::1")
                or request.headers.get("host") != app_config.PUBLIC_DOMAIN
                or request.headers.get("origin") != "https://" + app_config.PUBLIC_DOMAIN
                or request.headers.get("x-remote-user") != "asicadmin"):
            raise HTTPException(status_code=403, detail="Not authorized")
        if request.headers.get("content-type","").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(status_code=415, detail="JSON required")
        if (request.headers.get("content-length","").isdigit()
                and int(request.headers["content-length"]) > 512):
            raise HTTPException(status_code=413, detail="Request too large")
        body = await request.body()
        if len(body) > 512:
            raise HTTPException(status_code=413, detail="Request too large")
        try:
            item = json.loads(body)
        except (ValueError, UnicodeError):
            raise HTTPException(status_code=400, detail="Invalid JSON") from None
        if type(item) is not dict or set(item) != {"device","action"}:
            raise HTTPException(status_code=400, detail="Invalid fields")
        label, action = item["device"], item["action"]
        if (type(label) is not str
                or re.fullmatch(r"1\\.(?:[1-9]|[12][0-9]|30)",label) is None
                or type(action) is not str or action not in ("ON","OFF")):
            raise HTTPException(status_code=400, detail="Invalid circuit or action")
        result = await run_in_threadpool(
            request_tuya_switch, device=label, action=action, actor="asicadmin",
        )
        decision = result.get("decision")
        code = 200 if decision in ("REPORTED_TARGET","ALREADY_SET") else (
            409 if decision == "BLOCKED" else 502
        )
        return JSONResponse(status_code=code,content=result,
                            headers={"Cache-Control":"no-store"})

    return router


__all__ = ("create_power_devices_router",)
