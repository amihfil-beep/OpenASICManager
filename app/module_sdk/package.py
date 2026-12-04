"""Read-only inspection of third-party module archives (no installation).

Archive validation is NOT publisher authentication. No archive from this
module may be executed or extracted until a trusted signature verifier
and isolated runtime installer are available.
"""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import zipfile

from module_sdk.manifest import validate_manifest, InvalidModuleManifest

MAX_ARCHIVE_BYTES = 16 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 32 * 1024 * 1024
MAX_MEMBERS = 128
MAX_MANIFEST_BYTES = 16_384
MAX_RATIO = 100
SAFE_NAME = re.compile(r"[A-Za-z0-9._/-]+\\Z")


class InvalidModulePackage(ValueError):
    """Archive rejected before extraction or execution."""


@dataclass(frozen=True)
class ModulePackageInspection:
    module_id: str
    slug: str
    version: str
    sha256: str
    files: int
    uncompressed_bytes: int
    signed: bool = False
    executable: bool = False


def _safe_member(info):
    name = info.filename
    if (type(name) is not str or not name or len(name) > 250
            or "\\" in name or "\x00" in name
            or SAFE_NAME.fullmatch(name) is None):
        raise InvalidModulePackage("Unsafe package entry name")
    path = PurePosixPath(name)
    if (path.is_absolute() or any(bit in (".", "..") for bit in name.split("/"))
            or "//" in name or name.startswith("./")):
        raise InvalidModulePackage("Unsafe package member path")
    bits = stat.S_IFMT(info.external_attr >> 16)
    if bits not in (0, stat.S_IFREG, stat.S_IFDIR):
        raise InvalidModulePackage("Links and special files are not allowed")
    if info.is_dir():
        if bits not in (0, stat.S_IFDIR):
            raise InvalidModulePackage("Invalid directory metadata")
    elif bits == stat.S_IFDIR:
        raise InvalidModulePackage("Invalid regular file metadata")
    if (info.file_size < 0 or info.compress_size < 0
            or info.file_size > MAX_UNCOMPRESSED_BYTES
            or (info.file_size > 1024 and
                info.file_size > max(1, info.compress_size) * MAX_RATIO)):
        raise InvalidModulePackage("Excessive module archive compression")
    return name.rstrip("/")


def inspect_package(path):
    """Return sanitized metadata of a local ZIP; never extract or run code."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise InvalidModulePackage("Invalid module package")
    if path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise InvalidModulePackage("Package exceeds size limit")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while piece := stream.read(1_048_576):
            digest.update(piece)
    try:
        with zipfile.ZipFile(path, "r") as archive:
            members = archive.infolist()
            if not 1 <= len(members) <= MAX_MEMBERS:
                raise InvalidModulePackage("Invalid module package entry count")
            seen = set()
            total = 0
            for info in members:
                key = _safe_member(info)
                if key in seen:
                    raise InvalidModulePackage("Duplicate module package entry")
                seen.add(key)
                total += info.file_size
                if total > MAX_UNCOMPRESSED_BYTES:
                    raise InvalidModulePackage("Excessive package size")
            if "module.json" not in seen:
                raise InvalidModulePackage("Missing module.json")
            member = archive.getinfo("module.json")
            if member.is_dir() or member.file_size > MAX_MANIFEST_BYTES:
                raise InvalidModulePackage("Invalid module.json")
            raw = archive.read(member)
            if len(raw) > MAX_MANIFEST_BYTES:
                raise InvalidModulePackage("Oversized module.json")
            try:
                manifest = json.loads(raw.decode("utf-8"))
                data = validate_manifest(manifest)
            except (UnicodeError, ValueError, TypeError):
                raise InvalidModulePackage("Invalid module manifest") from None
            return ModulePackageInspection(
                module_id=data["id"],
                slug=data["slug"],
                version=data["version"],
                sha256=digest.hexdigest(),
                files=len(members),
                uncompressed_bytes=total,
            )
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, OSError):
        raise InvalidModulePackage("Invalid module ZIP archive") from None
