"""Root-controlled signed module package staging; cannot execute modules.

One transaction copies an archive to a private vault, verifies its detached
signature *after copying*, and then atomically publishes an immutable file.
No extraction, import, chmod +x, systemd activation or endpoint routing.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import stat
import tempfile

from module_sdk.signatures import (
    ModuleTrustError, VerifiedModulePackage, verify_signed_package,
)
from module_sdk.package import InvalidModulePackage

DEFAULT_VAULT = "/var/lib/openasicmanager/module-packages"


class ModuleStagingError(ValueError):
    """Sanitized module package staging failure."""


@dataclass(frozen=True)
class StagedModulePackage:
    module_id: str
    version: str
    publisher: str
    package_sha256: str
    package_path: str
    runtime_enabled: bool = False


def _private_directory(path, *, owner_uid):
    path = Path(path)
    try:
        if path.is_symlink():
            raise ModuleStagingError("Unsafe module vault path")
        if not path.exists():
            path.mkdir(mode=0o700)
        info = path.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != owner_uid
                or stat.S_IMODE(info.st_mode) != 0o700):
            raise ModuleStagingError("Unsafe module vault permissions")
    except OSError:
        raise ModuleStagingError("Cannot initialize module vault") from None
    return path


def stage_signed_package(package_path, signature_path, *,
                         trust_path, vault=DEFAULT_VAULT, owner_uid=0):
    """Copy, reverify, store privately. Signing is not code safety approval."""
    if os.geteuid() != owner_uid:
        raise ModuleStagingError("Module staging requires vault owner")
    vault = _private_directory(vault, owner_uid=owner_uid)
    archive_path = None
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", prefix=".module-staging-", suffix=".zip",
            dir=vault, delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            os.fchmod(handle.fileno(),0o600)
            with open(package_path, "rb") as source:
                copied = 0
                while data := source.read(1024 * 1024):
                    copied += len(data)
                    if copied > 16 * 1024 * 1024:
                        raise ModuleStagingError("Module package exceeds size limit")
                    handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        verified = verify_signed_package(
            temp_path, signature_path, trust_path=trust_path,
            trust_owner_uid=owner_uid,
        )
        safe_name = verified.package_sha256 + ".zip"
        folder = _private_directory(vault / verified.slug, owner_uid=owner_uid)
        archive_path = folder / safe_name
        if archive_path.exists() or archive_path.is_symlink():
            raise ModuleStagingError("Package already staged")
        # Hard-link publishes the immutable content only if the target is free.
        os.link(temp_path, archive_path, follow_symlinks=False)
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return StagedModulePackage(
            module_id=verified.module_id,
            version=verified.version,
            publisher=verified.publisher,
            package_sha256=verified.package_sha256,
            package_path=str(archive_path),
        )
    except (OSError, ModuleTrustError, InvalidModulePackage, ValueError):
        raise ModuleStagingError("Signed package staging rejected") from None
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def inspect_staged_package(staged_path, signature_path, *,
                           trust_path, owner_uid=0):
    """Reverify immutable staged package before a future install action."""
    path = Path(staged_path)
    if path.is_symlink() or not path.is_file():
        raise ModuleStagingError("Invalid staged package")
    try:
        info = path.lstat()
        if (info.st_uid != owner_uid or stat.S_IMODE(info.st_mode) != 0o600):
            raise ModuleStagingError("Unsafe staged package mode")
        return verify_signed_package(
            path, signature_path, trust_path=trust_path,
            trust_owner_uid=owner_uid,
        )
    except (ModuleTrustError, InvalidModulePackage):
        raise ModuleStagingError("Staged package verification failed") from None
