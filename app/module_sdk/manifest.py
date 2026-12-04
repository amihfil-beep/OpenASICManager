"""Module SDK v1 manifest parser and validator (M0, no code execution).

This is a pure, stdlib-only contract validator. It does NOT install packages,
register routes, grant scopes, start services, or connect to manufacturers.
"""
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


MANIFEST_SCHEMA = 1
MODULE_API_MAJOR = 1
ID_RE = re.compile(r"[a-z][a-z0-9]*(?:[.-][a-z][a-z0-9]*){2,15}\Z")
SLUG_RE = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*\Z")
VERSION_RE = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\Z")
CORE_API_RE = re.compile(r">=1\.0,<2\.0\Z")
SOCKET_RE = re.compile(r"unix:/run/openasicmanager-modules/[a-z][a-z0-9-]{0,62}/http\.sock\Z")
NAV_PATH_RE = re.compile(r"/modules/[a-z][a-z0-9-]{0,62}(?:/[a-zA-Z0-9_/-]*)?\Z")
_ALLOWED_PERMISSIONS = frozenset({
    "miners.read",
    "events.publish",
    "devices.read",
    "devices.control",
    "power.circuits.read",
    "power.circuits.switch",
    "cameras.read",
    "cameras.control",
    "valves.read",
    "valves.control",
})
_ROOT_FIELDS = frozenset({
    "schema", "id", "slug", "name", "version", "vendor", "core_api",
    "kind", "entry", "navigation", "permissions", "health",
})
_RESERVED_SLUGS = frozenset({"admin", "api", "core", "health", "modules", "system"})
MAX_MANIFEST_BYTES = 16_384


class InvalidModuleManifest(ValueError):
    """Invalid or incompatible module declaration; never contains raw secrets."""


def _check_exact(data, fields, label):
    if type(data) is not dict or set(data) != fields:
        raise InvalidModuleManifest("Invalid " + label + " fields")


def _text(value, label, min_length=1, max_length=128):
    if (type(value) is not str
            or not min_length <= len(value) <= max_length
            or value != value.strip()
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise InvalidModuleManifest("Invalid " + label)
    return value


def validate_manifest(raw):
    """Return a new normalized object. Never accepts arbitrary extension keys."""
    _check_exact(raw, _ROOT_FIELDS, "manifest")
    if type(raw["schema"]) is not int or raw["schema"] != MANIFEST_SCHEMA:
        raise InvalidModuleManifest("Incompatible module manifest schema")
    module_id = _text(raw["id"], "module id")
    if len(module_id) > 128 or not ID_RE.fullmatch(module_id):
        raise InvalidModuleManifest("Invalid module id")
    slug = _text(raw["slug"], "module slug", max_length=63)
    if not SLUG_RE.fullmatch(slug) or slug in _RESERVED_SLUGS:
        raise InvalidModuleManifest("Invalid module slug")
    name = _text(raw["name"], "display name", max_length=120)
    vendor = _text(raw["vendor"], "vendor", max_length=120)
    version = _text(raw["version"], "version", max_length=48)
    if VERSION_RE.fullmatch(version) is None:
        raise InvalidModuleManifest("Invalid module version")
    if raw["core_api"] != ">=1.0,<2.0":
        raise InvalidModuleManifest("Incompatible Core Module API")
    if raw["kind"] != "isolated-service":
        raise InvalidModuleManifest("Unsupported module runtime")

    entry = raw["entry"]
    _check_exact(entry, frozenset({"route_prefix", "upstream"}), "entry")
    route_prefix = "/modules/" + slug
    if entry["route_prefix"] != route_prefix:
        raise InvalidModuleManifest("Module route namespace mismatch")
    if entry["upstream"] != "unix:/run/openasicmanager-modules/" + slug + "/http.sock":
        raise InvalidModuleManifest("Invalid module upstream socket")

    navigation = raw["navigation"]
    if type(navigation) is not list or not 1 <= len(navigation) <= 8:
        raise InvalidModuleManifest("Invalid module navigation")
    seen_paths = set()
    for item in navigation:
        _check_exact(item, frozenset({"title", "path", "icon"}), "navigation")
        _text(item["title"], "navigation title", max_length=60)
        _text(item["icon"], "navigation icon", max_length=50)
        path = _text(item["path"], "navigation path", max_length=160)
        if not (path == route_prefix or path.startswith(route_prefix + "/")):
            raise InvalidModuleManifest("Navigation outside module namespace")
        if (NAV_PATH_RE.fullmatch(path) is None or "//" in path
                or ".." in path or path in seen_paths):
            raise InvalidModuleManifest("Unsafe or duplicate navigation path")
        seen_paths.add(path)

    permissions = raw["permissions"]
    if (type(permissions) is not list or len(permissions) > 20
            or len(permissions) != len(set(str(p) for p in permissions))):
        raise InvalidModuleManifest("Invalid module permission list")
    if any(type(p) is not str or p not in _ALLOWED_PERMISSIONS for p in permissions):
        raise InvalidModuleManifest("Unknown or invalid module permission")

    health = raw["health"]
    _check_exact(health, frozenset({"path"}), "health")
    if health["path"] != "/internal/health":
        raise InvalidModuleManifest("Invalid module health endpoint")

    # JSON serialization assures a clean deep copy and prevents external mutation.
    return json.loads(json.dumps(raw, ensure_ascii=False, sort_keys=True))


def read_manifest(path):
    """Read a small UTF-8 JSON manifest, refusing symlinks and large files."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise InvalidModuleManifest("Invalid manifest file")
    if path.stat().st_size > MAX_MANIFEST_BYTES:
        raise InvalidModuleManifest("Module manifest exceeds size limit")
    try:
        raw = path.read_bytes()
        if len(raw) > MAX_MANIFEST_BYTES:
            raise InvalidModuleManifest("Module manifest exceeds size limit")
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError, OSError):
        raise InvalidModuleManifest("Cannot parse module manifest") from None
    return validate_manifest(data)
