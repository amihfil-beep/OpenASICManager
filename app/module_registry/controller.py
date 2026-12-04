"""Root-only orchestration of signed demo module startup and shutdown.

This is NOT a generic third-party installer. M3 initially permits only the
read-only cameras_demo to prove identity, health and durable transitions.
Power Control and all manufacturer actuators remain on their existing paths.
"""
import json
import os
from pathlib import Path
import subprocess
import zipfile

from module_sdk.manifest import validate_manifest
from module_sdk.signatures import TRUST_PATH
from module_sdk.staging import inspect_staged_package
from module_sdk.supervisor import (
    ModuleRuntimeError, start_preprovisioned, stop_preprovisioned,
)
from module_sdk.health_transport import probe_module_health
from module_registry.repository import get_disabled_manifest
from module_registry.runtime import (
    ModuleLifecycleError, prepare_runtime, module_runtime_state,
    transition_runtime,
)


class ModuleControllerError(ValueError):
    """Refused module activation or uncertain service state."""


# Temporarily hard-allowlist the *non-hardware* SDK demonstration module.
# Removing this gate requires M4 power-worker authorization acceptance.
_ALLOWED_DEMO = {"cameras":frozenset({"cameras.read","events.publish"})}
VAULT_ROOT = Path("/var/lib/openasicmanager/module-packages")


def _require_root():
    if os.geteuid()!=0:
        raise ModuleControllerError("Module runtime administration requires root")


def _verified_archive(slug, archive, signature, *, trust_path,
                      vault_root, owner_uid):
    if slug not in _ALLOWED_DEMO:
        raise ModuleControllerError("Module requires independent runtime acceptance")
    root=Path(vault_root)
    path=Path(archive)
    if path.is_symlink() or path.parent!=root/slug:
        raise ModuleControllerError("Package is not in approved module vault")
    if len(path.name)!=68 or not path.name.endswith(".zip"):
        raise ModuleControllerError("Invalid staged module package filename")
    try:
        inspection=inspect_staged_package(
            path,signature,trust_path=trust_path,owner_uid=owner_uid)
    except (ValueError,OSError):
        raise ModuleControllerError("Staged package trust verification failed") from None
    if (inspection.slug!=slug or
            path.name!=inspection.package_sha256+".zip"):
        raise ModuleControllerError("Staged module identity mismatch")
    with zipfile.ZipFile(path,"r") as zip_file:
        manifest=validate_manifest(json.loads(zip_file.read("module.json")))
    if manifest["id"]!=inspection.module_id or manifest["version"]!=inspection.version:
        raise ModuleControllerError("Signed module metadata mismatch")
    stored=get_disabled_manifest(slug)
    if stored!=manifest:
        raise ModuleControllerError("Signed package differs from registered module")
    return inspection,manifest


def prepare_demo_module(slug, archive, signature, *, granted_scopes,
                        admin_actor, trust_path=TRUST_PATH,
                        vault_root=VAULT_ROOT, owner_uid=0):
    _require_root()
    if slug not in _ALLOWED_DEMO:
        raise ModuleControllerError("Module requires independent runtime acceptance")
    if admin_actor!="asicadmin":
        raise ModuleControllerError("Administrator approval required")
    evidence, manifest=_verified_archive(
        slug,archive,signature,trust_path=trust_path,
        vault_root=vault_root,owner_uid=owner_uid,
    )
    if (type(granted_scopes) not in (list,tuple)
            or any(type(scope) is not str for scope in granted_scopes)
            or len(granted_scopes)!=len(set(granted_scopes))
            or not set(granted_scopes).issubset(_ALLOWED_DEMO[slug])):
        raise ModuleControllerError("Module scope is not approved for demo")
    return prepare_runtime(
        manifest=manifest,sha256=evidence.package_sha256,
        publisher=evidence.publisher,approved_scopes=granted_scopes,
        approved_by=admin_actor,
    )


def activate_demo_module(slug, archive, signature, *,
                         trust_path=TRUST_PATH,vault_root=VAULT_ROOT,
                         runner=subprocess.run,health=probe_module_health,
                         owner_uid=0):
    _require_root()
    if slug not in _ALLOWED_DEMO:
        raise ModuleControllerError("Module requires independent runtime acceptance")
    evidence,manifest=_verified_archive(
        slug,archive,signature,trust_path=trust_path,
        vault_root=vault_root,owner_uid=owner_uid,
    )
    item=module_runtime_state(evidence.module_id)
    if (item is None or item["state"]!="PREPARED"
            or item["package_sha256"]!=evidence.package_sha256
            or item["publisher"]!=evidence.publisher
            or item["approved_by"]!="asicadmin"):
        raise ModuleControllerError("Module not prepared for this exact signed package")
    if not set(item["granted_scopes"]).issubset(_ALLOWED_DEMO[slug]):
        raise ModuleControllerError("Unapproved module permission scope")
    transition_runtime(evidence.module_id,"PREPARED","ACTIVATING")
    try:
        start_preprovisioned(slug,runner=runner,readiness=health)
        transition_runtime(evidence.module_id,"ACTIVATING","ENABLED")
    except Exception:
        # Never retry automatically after an uncertain activation.
        try:
            stop_preprovisioned(slug,runner=runner)
        except Exception:
            pass
        try:
            transition_runtime(
                evidence.module_id,"ACTIVATING","RECOVERY_REQUIRED",
                failure_reason="HEALTH_FAILED",
            )
        except ModuleLifecycleError:
            pass
        raise ModuleControllerError("Module activation failed; manual check required") from None
    return {"id":evidence.module_id,"state":"ENABLED"}


def disable_demo_module(slug, *, runner=subprocess.run):
    _require_root()
    if slug not in _ALLOWED_DEMO:
        raise ModuleControllerError("Module requires independent runtime acceptance")
    from module_registry.repository import get_disabled_manifest
    manifest=get_disabled_manifest(slug)
    item=module_runtime_state(manifest["id"])
    if item is None or item["state"] not in ("ENABLED","RECOVERY_REQUIRED"):
        raise ModuleControllerError("Module is not active or recoverable")
    current=item["state"]
    transition_runtime(manifest["id"],current,"DISABLING")
    try:
        stop_preprovisioned(slug,runner=runner)
        transition_runtime(manifest["id"],"DISABLING","DISABLED")
        return {"id":manifest["id"],"state":"DISABLED"}
    except Exception:
        try:
            transition_runtime(manifest["id"],"DISABLING","RECOVERY_REQUIRED",
                               failure_reason="STOP_FAILED")
        except ModuleLifecycleError:
            pass
        raise ModuleControllerError("Module stop uncertain; manual recovery required") from None
