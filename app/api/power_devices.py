"""Feature-gated, read-only power device inventory routes."""

import config as app_config
from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import JSONResponse

from power_devices.cache import read_cached_power, PowerCacheError
from power_devices.repository import list_power_devices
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
                return JSONResponse(
                    content=read_cached_power(
                        app_config.POWER_DEVICES_CACHE_PATH,
                        max_age=app_config.POWER_DEVICES_CACHE_MAX_AGE_SECONDS,
                    ),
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

    return router


__all__ = ("create_power_devices_router",)
