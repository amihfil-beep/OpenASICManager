"""Persistent module catalog; M1 registration is metadata-only and never executes code."""
import json
import sqlite3
import time

from db import db
from module_sdk.manifest import validate_manifest, InvalidModuleManifest


class ModuleRegistryError(ValueError):
    """Sanitized module registry failure."""


_SCHEMA = """
CREATE TABLE IF NOT EXISTS module_registry (
  module_id TEXT PRIMARY KEY NOT NULL,
  slug TEXT NOT NULL UNIQUE,
  version TEXT NOT NULL,
  name TEXT NOT NULL,
  vendor TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'INSTALLED_DISABLED'
    CHECK (state = 'INSTALLED_DISABLED'),
  manifest_json TEXT NOT NULL,
  installed_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
)
"""


def init_module_registry():
    """Idempotent schema setup, no external process activation."""
    conn = db()
    try:
        conn.execute(_SCHEMA)
        conn.commit()
    finally:
        conn.close()


def try_init_module_registry():
    """Never make ASIC/Telegram Core boot depend on an optional catalog."""
    try:
        init_module_registry()
    except (sqlite3.Error, OSError):
        return False
    return True


def safe_list_modules():
    """Return no untrusted records when optional registry is unavailable."""
    try:
        return list_modules()
    except (sqlite3.Error, OSError):
        raise ModuleRegistryError("Module catalog unavailable") from None


def register_disabled(manifest):
    """Record verified metadata. No route, permission or service is activated."""
    document = validate_manifest(manifest)
    raw = json.dumps(document, sort_keys=True, ensure_ascii=False,
                     separators=(",", ":"), allow_nan=False)
    if len(raw.encode("utf-8")) > 16_384:
        raise ModuleRegistryError("Manifest exceeds module metadata size limit")
    conn = db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT module_id,slug,version FROM module_registry WHERE module_id=?",
            (document["id"],),
        ).fetchone()
        if row is not None:
            raise ModuleRegistryError("Module ID already registered")
        if conn.execute(
            "SELECT 1 FROM module_registry WHERE slug=?", (document["slug"],)
        ).fetchone():
            raise ModuleRegistryError("Module slug already registered")
        now = int(time.time())
        conn.execute(
            """INSERT INTO module_registry(
                module_id,slug,version,name,vendor,state,
                manifest_json,installed_at,updated_at
            ) VALUES (?,?,?,?,?,'INSTALLED_DISABLED',?,?,?)""",
            (document["id"], document["slug"], document["version"],
             document["name"], document["vendor"], raw, now, now),
        )
        conn.commit()
        return {"id":document["id"],"slug":document["slug"],
                "state":"INSTALLED_DISABLED","version":document["version"]}
    except sqlite3.IntegrityError:
        conn.rollback()
        raise ModuleRegistryError("Conflicting module ID or slug") from None
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def list_modules():
    """Return sanitized module metadata; never expose secrets or transport paths."""
    conn = db()
    try:
        rows = conn.execute(
            """SELECT module_id,slug,version,name,vendor,state,installed_at
               FROM module_registry ORDER BY slug"""
        ).fetchall()
        return [
            {"id":r["module_id"],"slug":r["slug"],"version":r["version"],
             "name":r["name"],"vendor":r["vendor"],"state":r["state"],
             "installed_at":r["installed_at"],"enabled":False}
            for r in rows
        ]
    finally:
        conn.close()


def remove_disabled(module_id):
    """Remove only unactivated metadata; data, packages, services untouched."""
    if type(module_id) is not str or len(module_id) > 128:
        raise ModuleRegistryError("Invalid module ID")
    conn = db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        result = conn.execute(
            "DELETE FROM module_registry WHERE module_id=? AND state='INSTALLED_DISABLED'",
            (module_id,),
        )
        if result.rowcount != 1:
            raise ModuleRegistryError("Disabled module not found")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_module_navigation():
    """M1 deliberately returns empty: module activation arrives with M2 proxy."""
    return []
