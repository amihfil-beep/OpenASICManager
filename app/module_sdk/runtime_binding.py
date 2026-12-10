"""M4d activation preflight: verify content-addressed installation byte-for-byte.

No module code imports, shell execution, systemd invocation or user grants.
A successful preflight is NOT authorization to execute a module.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from module_sdk.manifest import SLUG_RE


SHA256 = re.compile(r"[0-9a-f]{64}\Z")
MAX_FILES = 128
MAX_TOTAL = 32 * 1024 * 1024
MAX_INDEX = 32_768


class ModuleBindingError(ValueError):
    """Refused an untrusted executable package selection."""


def _check_path(path, mode, owner_uid, directory):
    s = path.lstat()
    if (s.st_uid != owner_uid or stat.S_IMODE(s.st_mode) != mode
            or s.st_nlink != (None if directory else 1)
            or (not stat.S_ISDIR(s.st_mode) if directory
                else not stat.S_ISREG(s.st_mode))):
        # Directories legitimately have different link counts.
        if directory and (s.st_uid == owner_uid
                          and stat.S_IMODE(s.st_mode) == mode
                          and stat.S_ISDIR(s.st_mode)):
            return
        raise ModuleBindingError("Untrusted installed module path")


def verify_installed_version(*, slug, digest, root, owner_uid=0):
    """Check all installed bytes before selection for a separately reviewed unit.

    Verify the exact root/slug/digest path; never follow links and never
    execute or import the extracted files. This is a point-in-time check;
    execution later needs a pinned, independently verified immutable mount.
    """
    if (type(slug) is not str or len(slug) > 48
            or SLUG_RE.fullmatch(slug) is None
            or type(digest) is not str or SHA256.fullmatch(digest) is None
            or type(owner_uid) is not int or owner_uid < 0):
        raise ModuleBindingError("Invalid module installation identity")
    root = Path(root)
    folder = root / slug / digest
    try:
        _check_path(root, 0o700, owner_uid, True)
        _check_path(root / slug, 0o700, owner_uid, True)
        _check_path(folder, 0o500, owner_uid, True)
        index_file = folder / ".oam-install-evidence.json"
        _check_path(index_file, 0o400, owner_uid, False)
        if not 0 < index_file.stat().st_size <= MAX_INDEX:
            raise ModuleBindingError("Invalid evidence document size")
        def unique_pairs(pairs):
            obj = {}
            for k, v in pairs:
                if k in obj:
                    raise ModuleBindingError("Duplicate evidence field")
                obj[k] = v
            return obj
        index = json.loads(index_file.read_text("utf-8"),
                           object_pairs_hook=unique_pairs)
        if (type(index) is not dict
                or set(index) != {"schema", "id", "slug", "version",
                                  "package_sha256", "publisher", "files"}
                or type(index["schema"]) is not int or index["schema"] != 1
                or index["slug"] != slug or index["package_sha256"] != digest
                or type(index["files"]) is not dict
                or not 1 <= len(index["files"]) <= MAX_FILES):
            raise ModuleBindingError("Untrusted installation evidence")
        file_map = index["files"]
        for name, hexdigest in file_map.items():
            if (type(name) is not str or not name or len(name) > 250
                    or name.startswith("/") or "\\" in name
                    or any(part in ("", ".", "..") for part in name.split("/"))
                    or name == ".oam-install-evidence.json"
                    or type(hexdigest) is not str or SHA256.fullmatch(hexdigest) is None):
                raise ModuleBindingError("Unsafe evidence file path")
        seen = set()
        total = 0
        for parent, directories, files in os.walk(folder, followlinks=False):
            location = Path(parent)
            mode = 0o500 if location == folder else 0o500
            _check_path(location, mode, owner_uid, True)
            for d in directories:
                _check_path(location / d, 0o500, owner_uid, True)
            for f in files:
                source = location / f
                _check_path(source, 0o400, owner_uid, False)
                relative = source.relative_to(folder).as_posix()
                if relative == ".oam-install-evidence.json":
                    continue
                if relative not in file_map:
                    raise ModuleBindingError("Unrecorded module file")
                hasher = hashlib.sha256()
                with source.open("rb") as stream:
                    while chunk := stream.read(65536):
                        total += len(chunk)
                        if total > MAX_TOTAL:
                            raise ModuleBindingError("Installed module too large")
                        hasher.update(chunk)
                if hasher.hexdigest() != file_map[relative]:
                    raise ModuleBindingError("Installed module file modified")
                seen.add(relative)
        if seen != set(file_map):
            raise ModuleBindingError("Missing installed module file")
        return {"slug": slug, "package_sha256": digest,
                "module_id": index["id"], "version": index["version"],
                "publisher": index["publisher"], "verified_files": len(seen),
                "ready_to_execute": False}
    except (OSError, UnicodeError, TypeError, ValueError):
        raise ModuleBindingError("Installed module integrity rejected") from None
