"""M4d staging verifier: exported Power tree must exactly match M4c evidence.

Inspects an administrator-provisioned tree, with no execution/systemd calls.
Installed code is group-readable by oam-power but never group-writable.
"""
import hashlib
import json
import os
from pathlib import Path
import stat

from module_sdk.runtime_binding import SHA256

MAX_FILES = 128
MAX_BYTES = 32 * 1024 * 1024
MAX_INDEX = 32_768


class PowerRuntimeIntegrityError(ValueError):
    """Refused an untrusted executable runtime tree."""


def _check(path, *, uid, gid, mode, directory):
    s = path.lstat()
    if (s.st_uid != uid or s.st_gid != gid
            or stat.S_IMODE(s.st_mode) != mode
            or (not stat.S_ISDIR(s.st_mode) if directory
                else not stat.S_ISREG(s.st_mode))
            or (not directory and s.st_nlink != 1)):
        raise PowerRuntimeIntegrityError("Unsafe Power runtime object")


def verify_power_runtime(*, digest, exec_root, owner_uid=0, module_gid):
    """Verify all exported bytes, links, ownership, permissions and inventory.

    This is still a point-in-time filesystem check. The future launcher
    must independently pin execution and address TOCTOU before use.
    """
    if (type(digest) is not str or SHA256.fullmatch(digest) is None
            or type(owner_uid) is not int or owner_uid < 0
            or type(module_gid) is not int or module_gid < 0):
        raise PowerRuntimeIntegrityError("Invalid runtime identity")
    root = Path(exec_root)
    base = root / "power"
    folder = base / digest
    try:
        # Only the dedicated group can traverse the Power subtree.
        expected_root_gid = 0 if owner_uid == 0 else os.getegid()
        _check(root, uid=owner_uid, gid=expected_root_gid, mode=0o755,
               directory=True)
        _check(base, uid=owner_uid, gid=module_gid, mode=0o750,
               directory=True)
        _check(folder, uid=owner_uid, gid=module_gid, mode=0o550,
               directory=True)
        index = folder / ".oam-install-evidence.json"
        _check(index, uid=owner_uid, gid=module_gid, mode=0o440,
               directory=False)
        if not 0 < index.stat().st_size <= MAX_INDEX:
            raise PowerRuntimeIntegrityError("Invalid exported evidence size")
        def no_duplicates(pairs):
            obj = {}
            for key, value in pairs:
                if key in obj:
                    raise PowerRuntimeIntegrityError("Duplicate evidence property")
                obj[key] = value
            return obj
        manifest = json.loads(index.read_text("utf-8"),
                              object_pairs_hook=no_duplicates)
        if (type(manifest) is not dict
                or set(manifest) != {"schema", "id", "slug", "version",
                                    "publisher", "package_sha256", "files"}
                or type(manifest["schema"]) is not int or manifest["schema"] != 1
                or manifest["slug"] != "power"
                or manifest["package_sha256"] != digest
                or type(manifest["files"]) is not dict
                or not 1 <= len(manifest["files"]) <= MAX_FILES):
            raise PowerRuntimeIntegrityError("Untrusted Power runtime evidence")
        file_map = manifest["files"]
        for name, hexdigest in file_map.items():
            if (type(name) is not str or not name
                    or any(p in ("", ".", "..") for p in name.split("/"))
                    or name.startswith("/") or "\\" in name
                    or name == ".oam-install-evidence.json"
                    or type(hexdigest) is not str
                    or SHA256.fullmatch(hexdigest) is None):
                raise PowerRuntimeIntegrityError("Invalid evidence entry")
        found = set()
        total = 0
        for parent, directories, files in os.walk(folder, followlinks=False):
            here = Path(parent)
            _check(here, uid=owner_uid, gid=module_gid, mode=0o550,
                   directory=True)
            for name in directories:
                _check(here / name, uid=owner_uid, gid=module_gid, mode=0o550,
                       directory=True)
            for name in files:
                path = here / name
                _check(path, uid=owner_uid, gid=module_gid, mode=0o440,
                       directory=False)
                relative = path.relative_to(folder).as_posix()
                if relative == ".oam-install-evidence.json":
                    continue
                if relative not in file_map:
                    raise PowerRuntimeIntegrityError("Unexpected module payload")
                digest_file = hashlib.sha256()
                descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
                try:
                    with os.fdopen(descriptor, "rb") as stream:
                        while block := stream.read(65536):
                            total += len(block)
                            if total > MAX_BYTES:
                                raise PowerRuntimeIntegrityError("Runtime size limit")
                            digest_file.update(block)
                except BaseException:
                    # fdopen owns the descriptor on entry.
                    raise
                if digest_file.hexdigest() != file_map[relative]:
                    raise PowerRuntimeIntegrityError("Modified runtime payload")
                found.add(relative)
        if found != set(file_map):
            raise PowerRuntimeIntegrityError("Incomplete module payload")
        return {"slug": "power", "digest": digest,
                "module_id": manifest["id"], "version": manifest["version"],
                "verified_files": len(found), "runtime_verified": True,
                "activation_authorized": False, "hardware_dispatch": False}
    except (OSError, UnicodeError, TypeError, ValueError):
        raise PowerRuntimeIntegrityError("Power runtime integrity rejected") from None
