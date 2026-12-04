"""Durable module lifecycle state for independently supervised services.

Core ASIC/Telegram startup must not depend on this optional table.
The runtime ledger is separate from the metadata registry. In-flight states
are not automatically retried after application or host restart.
"""
import json
import re
import sqlite3
import time

from db import db
from module_sdk.manifest import validate_manifest


class ModuleLifecycleError(ValueError):
    """Refused or uncertain module lifecycle operation."""


_SCHEMA = """
CREATE TABLE IF NOT EXISTS module_runtime (
    module_id TEXT PRIMARY KEY NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL
      CHECK (state IN ('PREPARED','ACTIVATING','ENABLED',
                      'DISABLING','DISABLED','RECOVERY_REQUIRED')),
    package_sha256 TEXT NOT NULL,
    publisher TEXT NOT NULL,
    granted_scopes_json TEXT NOT NULL,
    approved_by TEXT NOT NULL,
    updated_at INTEGER NOT NULL,
    failure_reason TEXT
)
"""
_GUARD_UPDATE = """
CREATE TRIGGER IF NOT EXISTS module_runtime_registry_update_guard
BEFORE UPDATE ON module_registry
WHEN EXISTS (
  SELECT 1 FROM module_runtime
  WHERE module_id=OLD.module_id AND state NOT IN ('DISABLED')
)
BEGIN SELECT RAISE(ABORT, 'module runtime active or pending'); END
"""
_GUARD_DELETE = """
CREATE TRIGGER IF NOT EXISTS module_runtime_registry_delete_guard
BEFORE DELETE ON module_registry
WHEN EXISTS (
  SELECT 1 FROM module_runtime
  WHERE module_id=OLD.module_id
)
BEGIN SELECT RAISE(ABORT, 'module runtime record must be removed first'); END
"""
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_ALLOWED_EDGES = frozenset({
    ("PREPARED","ACTIVATING"),
    ("ACTIVATING","ENABLED"),
    ("ACTIVATING","RECOVERY_REQUIRED"),
    ("ENABLED","DISABLING"),
    ("DISABLING","DISABLED"),
    ("DISABLING","RECOVERY_REQUIRED"),
    ("RECOVERY_REQUIRED","DISABLING"),
    ("PREPARED","DISABLED"),
})


def init_runtime_store():
    conn=db()
    try:
        # Metadata table must be initialized earlier by Core.
        conn.execute(_SCHEMA)
        conn.execute(_GUARD_UPDATE)
        conn.execute(_GUARD_DELETE)
        conn.commit()
    finally:
        conn.close()


def try_init_runtime_store():
    try:
        init_runtime_store()
    except (sqlite3.Error,OSError):
        return False
    return True


def prepare_runtime(*, manifest, sha256, publisher, approved_scopes,
                    approved_by):
    """Record operator-approved package evidence; does not execute services.

    Trust of this evidence must be verified by privileged caller first.
    This method cannot activate a module on its own.
    """
    document=validate_manifest(manifest)
    if type(sha256) is not str or _SHA256.fullmatch(sha256) is None:
        raise ModuleLifecycleError("Invalid signed package digest")
    if type(publisher) is not str or not 1<=len(publisher)<=128:
        raise ModuleLifecycleError("Invalid publisher")
    if approved_by != "asicadmin":
        raise ModuleLifecycleError("Administrator approval required")
    if (type(approved_scopes) not in (list,tuple)
            or len(approved_scopes)!=len(set(str(x) for x in approved_scopes))
            or any(type(scope) is not str for scope in approved_scopes)):
        raise ModuleLifecycleError("Invalid module grants")
    if not set(approved_scopes).issubset(document["permissions"]):
        raise ModuleLifecycleError("Undeclared module permissions")
    conn=db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row=conn.execute(
            "SELECT module_id,slug,version,manifest_json FROM module_registry WHERE module_id=?",
            (document["id"],),
        ).fetchone()
        if row is None or row["slug"]!=document["slug"] or row["version"]!=document["version"]:
            raise ModuleLifecycleError("Module registry record mismatch")
        try:
            stored=validate_manifest(json.loads(row["manifest_json"]))
        except (ValueError,TypeError):
            raise ModuleLifecycleError("Corrupt module metadata") from None
        if stored!=document:
            raise ModuleLifecycleError("Signed package differs from registered manifest")
        existing=conn.execute(
            "SELECT state FROM module_runtime WHERE module_id=?",
            (document["id"],),
        ).fetchone()
        if existing is not None and existing["state"]!="DISABLED":
            raise ModuleLifecycleError("Module runtime already prepared or active")
        now=int(time.time())
        conn.execute(
            """INSERT INTO module_runtime(
                module_id,slug,state,package_sha256,publisher,
                granted_scopes_json,approved_by,updated_at,failure_reason
               ) VALUES (?,?,'PREPARED',?,?,?,?,?,NULL)
               ON CONFLICT(module_id) DO UPDATE SET
                 state='PREPARED',
                 package_sha256=excluded.package_sha256,
                 publisher=excluded.publisher,
                 granted_scopes_json=excluded.granted_scopes_json,
                 approved_by=excluded.approved_by,
                 updated_at=excluded.updated_at,
                 failure_reason=NULL""",
            (document["id"],document["slug"],sha256,publisher,
             json.dumps(approved_scopes,sort_keys=True),approved_by,now),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        raise ModuleLifecycleError("Module runtime identity conflict") from None
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
    return {"id":document["id"],"state":"PREPARED","enabled":False}


def module_runtime_state(module_id):
    conn=db()
    try:
        row=conn.execute(
            """SELECT module_id,slug,state,package_sha256,publisher,
                      granted_scopes_json,approved_by,failure_reason
                 FROM module_runtime WHERE module_id=?""",
            (module_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "id":row["module_id"],"slug":row["slug"],
            "state":row["state"],"package_sha256":row["package_sha256"],
            "publisher":row["publisher"],
            "granted_scopes":json.loads(row["granted_scopes_json"]),
            "approved_by":row["approved_by"],
            "failure_reason":row["failure_reason"],
        }
    finally:
        conn.close()


def transition_runtime(module_id,from_state,to_state,*,failure_reason=None):
    """Atomic CAS state transition. A crash stays pending until manual recovery."""
    if (type(module_id) is not str or
            (from_state,to_state) not in _ALLOWED_EDGES):
        raise ModuleLifecycleError("Forbidden runtime transition")
    if failure_reason not in (None,"HEALTH_FAILED","STOP_FAILED","STATE_UNKNOWN"):
        raise ModuleLifecycleError("Invalid runtime failure reason")
    conn=db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        changed=conn.execute(
            """UPDATE module_runtime
                 SET state=?,updated_at=?,failure_reason=?
               WHERE module_id=? AND state=?""",
            (to_state,int(time.time()),failure_reason,module_id,from_state),
        )
        if changed.rowcount!=1:
            raise ModuleLifecycleError("Concurrent or invalid module state")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
    return {"id":module_id,"state":to_state,"enabled":to_state=="ENABLED"}


def discard_disabled_runtime(module_id):
    """Forget deactivated runtime record before metadata removal."""
    conn=db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        result=conn.execute(
            "DELETE FROM module_runtime WHERE module_id=? AND state='DISABLED'",
            (module_id,),
        )
        if result.rowcount!=1:
            raise ModuleLifecycleError("Disabled runtime record not found")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
