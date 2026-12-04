"""Tuya Power legacy routes and gated M4 module-compatible aliases."""

import json
import re

import config as app_config
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from power_devices.tuya_control_client import request_tuya_switch
from power_devices.module_compat import (
    POWER_READ, POWER_SWITCH, power_access, power_control_ready, power_mode,
)

from power_devices.cache import read_cached_power, PowerCacheError
from power_devices.repository import list_power_devices
from ui.power_devices import power_devices_html


def create_power_devices_router():
    router = APIRouter()

    def require_enabled():
        if not power_access(POWER_READ):
            raise HTTPException(status_code=404, detail="Not found")

    def require_module_alias():
        if power_mode() != "module":
            raise HTTPException(status_code=404, detail="Not found")
        require_enabled()

    @router.get("/power")
    def power_page():
        require_enabled()
        return Response(
            content=power_devices_html(module_mode=power_mode() == "module"),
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
                    power_control_ready()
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

    @router.post("/api/power/control/execute")
    async def execute_power_control(request: Request):
        """One user-initiated ON/OFF, no OTP or automatic retry."""
        require_enabled()
        if not power_control_ready():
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
                or re.fullmatch(r"1\.(?:[1-9]|[12][0-9]|30)",label) is None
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

    # M4 canonical URLs are enabled only by an explicit module-mode cutover.
    # Old URLs remain compatibility aliases to the EXACT same handlers.
    # No extra electrical worker or retry path is introduced.
    def module_page():
        require_module_alias()
        return power_page()

    def module_inventory():
        require_module_alias()
        return power_inventory()

    async def module_execute(request: Request):
        require_module_alias()
        return await execute_power_control(request)

    router.add_api_route(
        "/modules/power", module_page, methods=["GET"],
        include_in_schema=False,
    )
    router.add_api_route(
        "/api/modules/power/devices", module_inventory, methods=["GET"],
        include_in_schema=False,
    )
    router.add_api_route(
        "/api/modules/power/control/execute", module_execute,
        methods=["POST"], include_in_schema=False,
    )

    return router


__all__ = ("create_power_devices_router",)
