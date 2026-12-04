"""Power Control official module compatibility gate (M4).

Existing 0.11.2 users continue on LEGACY mode without registry dependency.
MODULE mode is an explicit opt-in migration, requires the enabled signed
module record plus admin grants, and never silently falls back to LEGACY.

This adapter never sends any Tuya commands. The existing root-owned worker
and UNKNOWN journal remain the only actual switching implementation.
"""
import json
import sqlite3

import config as app_config
from db import db
from module_sdk.manifest import validate_manifest


POWER_ID = "org.openasicmanager.power"
POWER_SLUG = "power"
POWER_READ = "power.circuits.read"
POWER_SWITCH = "power.circuits.switch"
SUPPORTED_MODES = frozenset({"legacy", "module", "off"})


def power_mode():
    value=getattr(app_config, "POWER_MODULE_MODE", "legacy")
    if type(value) is not str or value not in SUPPORTED_MODES:
        return "off"
    return value


def _registered_power():
    """Fail closed on any corrupt, missing or incomplete module evidence."""
    try:
        conn=db()
    except (sqlite3.Error, OSError):
        return None
    try:
        row=conn.execute(
            """SELECT m.manifest_json,m.version,m.slug,r.state,
                      r.granted_scopes_json,r.publisher,r.package_sha256
               FROM module_registry m JOIN module_runtime r
                 ON r.module_id=m.module_id
              WHERE m.module_id=?""",(POWER_ID,),
        ).fetchone()
        if row is None or row["slug"]!=POWER_SLUG or row["state"]!="ENABLED":
            return None
        manifest=validate_manifest(json.loads(row["manifest_json"]))
        if (manifest["id"]!=POWER_ID or manifest["slug"]!=POWER_SLUG
                or manifest["version"]!=row["version"]
                or type(row["publisher"]) is not str
                or not row["publisher"]):
            return None
        digest=row["package_sha256"]
        if (type(digest) is not str or len(digest)!=64
                or any(c not in "0123456789abcdef" for c in digest)):
            return None
        grants=json.loads(row["granted_scopes_json"])
        if (type(grants) is not list
                or any(type(scope) is not str for scope in grants)
                or len(grants)!=len(set(grants))
                or not set(grants).issubset(manifest["permissions"])):
            return None
        return frozenset(grants)
    except (sqlite3.Error,ValueError,TypeError,KeyError):
        return None
    finally:
        conn.close()


def power_access(scope):
    """Return bool; power API checks additional operator identity separately."""
    mode=power_mode()
    if mode=="off" or not app_config.POWER_DEVICES_ENABLED:
        return False
    if mode=="legacy":
        return scope in (POWER_READ,POWER_SWITCH)
    if mode=="module":
        scopes=_registered_power()
        return scopes is not None and scope in scopes
    return False


def power_control_ready():
    """Control is disabled without both module grants and existing worker flag."""
    return (
        power_access(POWER_SWITCH)
        and app_config.POWER_TUYA_CONTROL_ENABLED is True
        and (power_mode() == "legacy" or
             getattr(app_config, "POWER_MODULE_DISPATCH_APPROVED", False) is True)
    )
