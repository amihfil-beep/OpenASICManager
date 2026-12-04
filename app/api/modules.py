"""Read-only Module Manager v1 registry routes.

No module install or execution via HTTP in M1.
"""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

import config as app_config
from module_registry.repository import safe_list_modules, ModuleRegistryError


def _check_admin(request):
    if (getattr(request.client, "host", None) not in ("127.0.0.1", "::1")
            or request.headers.get("host") != app_config.PUBLIC_DOMAIN
            or request.headers.get("x-remote-user") != "asicadmin"):
        raise HTTPException(status_code=403, detail="Not authorized")


def create_module_registry_router():
    router = APIRouter()

    @router.get("/modules", response_class=HTMLResponse)
    def manager_page(request: Request):
        _check_admin(request)
        from ui.modules import module_manager_html
        return HTMLResponse(
            content=module_manager_html(),
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/api/modules")
    def catalog(request: Request):
        _check_admin(request)
        try:
            entries = safe_list_modules()
        except ModuleRegistryError:
            raise HTTPException(status_code=503, detail="Module registry unavailable") from None
        return JSONResponse(
            {"schema":1,"modules":entries,"stage":"M1_METADATA_ONLY",
             "runtime_management_available":False},
            headers={"Cache-Control":"no-store"},
        )

    return router
