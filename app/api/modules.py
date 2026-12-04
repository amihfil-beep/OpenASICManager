"""Core module manager: metadata lifecycle only, never executes module code.

Any executable package, service activation, proxy routing and grants remain
disabled until isolated runtime attestation in a later milestone.
"""
import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

import config as app_config
from module_sdk.manifest import InvalidModuleManifest
from module_registry.repository import (
    ModuleRegistryError, safe_list_modules, get_disabled_manifest,
    register_disabled, update_disabled, remove_disabled_by_slug,
)


MAX_MODULE_BODY = 16_384


def _check_admin(request, *, write=False):
    if (getattr(request.client, "host", None) not in ("127.0.0.1", "::1")
            or request.headers.get("host") != app_config.PUBLIC_DOMAIN
            or request.headers.get("x-remote-user") != "asicadmin"):
        raise HTTPException(status_code=403, detail="Not authorized")
    if write and request.headers.get("origin") != "https://" + app_config.PUBLIC_DOMAIN:
        raise HTTPException(status_code=403, detail="Cross-origin operation denied")


async def _manifest_body(request):
    if (request.headers.get("content-type", "").split(";")[0].strip().lower()
            != "application/json"):
        raise HTTPException(status_code=415, detail="JSON required")
    size = request.headers.get("content-length")
    if size is not None and (not size.isdecimal() or int(size) > MAX_MODULE_BODY):
        raise HTTPException(status_code=413, detail="Module manifest too large")
    body = await request.body()
    if len(body) > MAX_MODULE_BODY:
        raise HTTPException(status_code=413, detail="Module manifest too large")
    try:
        document = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeError):
        raise HTTPException(status_code=400, detail="Invalid module JSON") from None
    if type(document) is not dict:
        raise HTTPException(status_code=400, detail="Invalid module manifest")
    return document


def _error(exc):
    if isinstance(exc, InvalidModuleManifest):
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if isinstance(exc, ModuleRegistryError):
        raise HTTPException(status_code=409, detail=str(exc)) from None
    raise HTTPException(status_code=503, detail="Module catalog unavailable")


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
            {"schema":1,"modules":entries,"stage":"M1_METADATA_LIFECYCLE",
             "runtime_management_available":False,
             "actions":{"register":True,"update":True,"remove":True,
                        "enable":False,"install_package":False}},
            headers={"Cache-Control":"no-store"},
        )

    @router.get("/api/modules/metadata/{slug}")
    def detail(slug: str, request: Request):
        _check_admin(request)
        try:
            manifest = get_disabled_manifest(slug)
        except ModuleRegistryError as exc:
            _error(exc)
        return JSONResponse(
            {"manifest":manifest,"state":"INSTALLED_DISABLED",
             "permissions_granted":[],"runtime_enabled":False},
            headers={"Cache-Control":"no-store"},
        )

    @router.post("/api/modules/metadata")
    async def register(request: Request):
        _check_admin(request, write=True)
        document = await _manifest_body(request)
        try:
            result = register_disabled(document)
        except (ModuleRegistryError, InvalidModuleManifest) as exc:
            _error(exc)
        return JSONResponse({"module":result,"runtime_enabled":False},
                            status_code=201,headers={"Cache-Control":"no-store"})

    @router.put("/api/modules/metadata/{slug}")
    async def update(slug: str, request: Request):
        _check_admin(request, write=True)
        document = await _manifest_body(request)
        if document.get("slug") != slug:
            raise HTTPException(status_code=400, detail="Module slug mismatch")
        try:
            result = update_disabled(document)
        except (ModuleRegistryError, InvalidModuleManifest) as exc:
            _error(exc)
        return JSONResponse({"module":result,"runtime_enabled":False},
                            headers={"Cache-Control":"no-store"})

    @router.delete("/api/modules/metadata/{slug}")
    def remove(slug: str, request: Request):
        _check_admin(request, write=True)
        try:
            remove_disabled_by_slug(slug)
        except ModuleRegistryError as exc:
            _error(exc)
        return JSONResponse({"removed":slug,"executables_removed":False},
                            headers={"Cache-Control":"no-store"})

    return router
