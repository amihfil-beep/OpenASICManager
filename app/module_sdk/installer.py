"""M4c: signed, versioned *installation only* (never activate code).

A verified archive is copied to a private, content-addressed, read-only
directory. The install API does not write systemd units or execute anything.
The archive is re-verified in a private snapshot before extraction.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import zipfile

from module_sdk.package import _safe_member, inspect_package, InvalidModulePackage
from module_sdk.signatures import verify_signed_package, ModuleTrustError, TRUST_PATH


class ModuleInstallError(ValueError):
    """Refused unsigned, modified, or unsafe module installation."""


DEFAULT_ROOT = "/var/lib/openasicmanager/module-runtime"
MAX_BYTES = 16 * 1024 * 1024
MAX_OUTPUT = 32 * 1024 * 1024


def _directory(path, owner_uid):
    if path.is_symlink():
        raise ModuleInstallError("Symlink in module installation path")
    path.mkdir(mode=0o700, exist_ok=True)
    s = path.lstat()
    if (not stat.S_ISDIR(s.st_mode) or s.st_uid != owner_uid
            or stat.S_IMODE(s.st_mode) != 0o700):
        raise ModuleInstallError("Untrusted module installation directory")


def install_signed_snapshot(archive, signature, *, trust_path=TRUST_PATH,
                            root=DEFAULT_ROOT, owner_uid=0):
    """Publish immutable installation; return evidence, not execution grant.

    Caller must independently review executable contents, provision systemd
    and authorize runtime activation. Existing versions are not replaced.
    """
    if os.geteuid() != owner_uid:
        raise ModuleInstallError("Installer requires trusted local administrator")
    root = Path(root)
    _directory(root, owner_uid)
    scratch = None
    phase = 'snapshot'
    try:
        # Private snapshot prevents verification/extraction from different inputs.
        scratch = Path(tempfile.mkdtemp(prefix=".install-", dir=root))
        os.chmod(scratch, 0o700)
        snapshot = scratch / "package.zip"
        digest = hashlib.sha256()
        with open(archive, "rb") as source, snapshot.open("xb") as target:
            os.chmod(snapshot, 0o600)
            size = 0
            while chunk := source.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ModuleInstallError("Archive exceeds size limit")
                digest.update(chunk)
                target.write(chunk)
            target.flush()
            os.fsync(target.fileno())
        phase = 'signature'
        evidence = verify_signed_package(
            snapshot, signature, trust_path=trust_path, trust_owner_uid=owner_uid
        )
        if digest.hexdigest() != evidence.package_sha256:
            raise ModuleInstallError("Package changed during verification")
        # inspect_package validates all member names, archive limits and manifest.
        phase = 'inspection'
        inspection = inspect_package(snapshot)
        if (inspection.sha256 != evidence.package_sha256
                or inspection.slug != evidence.slug
                or inspection.version != evidence.version):
            raise ModuleInstallError("Signed package identity mismatch")
        phase = 'extract'
        slug_dir = root / evidence.slug
        _directory(slug_dir, owner_uid)
        version_dir = slug_dir / evidence.package_sha256
        if version_dir.exists() or version_dir.is_symlink():
            raise ModuleInstallError("Signed module version already installed")
        payload = scratch / "payload"
        payload.mkdir(mode=0o700)
        entries = {}
        with zipfile.ZipFile(snapshot) as zipped:
            total = 0
            for info in zipped.infolist():
                name = _safe_member(info)
                path = payload.joinpath(*name.split("/"))
                if info.is_dir():
                    path.mkdir(parents=True, exist_ok=True, mode=0o700)
                    continue
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                if path.exists() or path.is_symlink():
                    raise ModuleInstallError("Duplicate or overlapping entry")
                file_hash = hashlib.sha256()
                with zipped.open(info) as inp, path.open("xb") as out:
                    while chunk := inp.read(65536):
                        total += len(chunk)
                        if total > MAX_OUTPUT:
                            raise ModuleInstallError("Expanded package limit exceeded")
                        out.write(chunk)
                        file_hash.update(chunk)
                    out.flush()
                    os.fsync(out.fileno())
                os.chmod(path, 0o400)
                entries[name] = file_hash.hexdigest()
        # This inventory binds the extracted bytes back to the signed ZIP.
        index = {"schema": 1, "id": evidence.module_id, "slug": evidence.slug,
                 "version": evidence.version, "package_sha256": evidence.package_sha256,
                 "publisher": evidence.publisher, "files": entries}
        meta = payload / ".oam-install-evidence.json"
        if meta.exists():
            raise ModuleInstallError("Reserved metadata filename collision")
        meta.write_text(json.dumps(index, sort_keys=True), encoding="utf-8")
        os.chmod(meta, 0o400)
        for directory, dirs, files in os.walk(payload):
            for d in dirs:
                os.chmod(os.path.join(directory, d), 0o500)
        phase = 'publish'
        os.replace(payload, version_dir)  # same filesystem, no overwrite checked
        os.chmod(version_dir, 0o500)
        phase = 'directory-fsync'
        dir_fd = os.open(slug_dir, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
        return {"id": evidence.module_id, "version": evidence.version,
                "digest": evidence.package_sha256, "path": str(version_dir),
                "active": False}
    except (OSError, ValueError, zipfile.BadZipFile, EOFError) as exc:
        raise ModuleInstallError("Signed module installation rejected at " + phase + " (" + type(exc).__name__ + ")") from None
    finally:
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)
