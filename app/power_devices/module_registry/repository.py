"""Read-only official Power module grant lookup from Core registry."""
import json
import sqlite3

from db import db
from module_sdk.manifest import validate_manifest


POWER_ID="org.openasicmanager.power"
POWER_SLUG="power"


def registered_power_scopes():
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

