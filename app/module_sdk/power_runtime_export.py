"""M4d/3: sealed, digest-pinned Power runtime export; NEVER executes modules.

Source is M4c's owner-only signed installation. Destination is a separately
provisioned root-owned/group-readable runtime tree. The function only copies
and verifies bytes. It never writes a unit or calls systemctl.

The export alone is not approval of package code or physical dispatch.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile

from module_sdk.runtime_binding import (
    SHA256, ModuleBindingError, verify_installed_version,
)

DEFAULT_EXEC_ROOT = "/opt/openasicmanager/module-exec"


class RuntimeExportError(ValueError):
    """Refused runtime export; release not authorized to execute."""


def _check_dir(path, uid, gid, mode):
    info = path.lstat()  # do not follow a symlink at this path
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != uid
            or info.st_gid != gid or stat.S_IMODE(info.st_mode) != mode):
        raise RuntimeExportError("Unsafe runtime export directory")


def _safe_copy(source, destination, expected_sha, *, gid):
    """Copy one validated file without following its final symlink."""
    if type(expected_sha) is not str or SHA256.fullmatch(expected_sha) is None:
        raise RuntimeExportError("Invalid signed file fingerprint")
    info = source.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise RuntimeExportError("Invalid source file")
    digest = hashlib.sha256()
    size = 0
    source_fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        # x mode rejects an existing path and guarantees no accidental replace
        with os.fdopen(source_fd, "rb") as stream, destination.open("xb") as target:
            source_fd = -1
            while chunk := stream.read(65536):
                size += len(chunk)
                if size > 32 * 1024 * 1024:
                    raise RuntimeExportError("Module file size exceeded")
                digest.update(chunk)
                target.write(chunk)
            target.flush()
            os.fsync(target.fileno())
        if digest.hexdigest() != expected_sha:
            raise RuntimeExportError("Module changed during export")
        os.chown(destination, os.geteuid(), gid, follow_symlinks=False)
        os.chmod(destination, 0o440, follow_symlinks=False)
    finally:
        if source_fd >= 0:
            os.close(source_fd)


def export_power_runtime(*, digest, source_root, exec_root=DEFAULT_EXEC_ROOT,
                         owner_uid=0, module_gid):
    """Copy fully verified release to dedicated read-only version directory.

    Privileged deployment must pre-provision:
       exec_root: root-owned root-group 0755
       exec_root/power: root-owned module-group 0750
    This function never creates or changes those trust anchors.
    """
    if (type(digest) is not str or SHA256.fullmatch(digest) is None
            or type(owner_uid) is not int or owner_uid < 0
            or type(module_gid) is not int or module_gid < 0
            or os.geteuid() != owner_uid):
        raise RuntimeExportError("Invalid privileged export request")
    source_root = Path(source_root)
    exec_root = Path(exec_root)
    target_parent = exec_root / "power"
    temp = None
    try:
        _check_dir(exec_root, owner_uid, 0 if owner_uid == 0 else os.getegid(), 0o755)
        _check_dir(target_parent, owner_uid, module_gid, 0o750)
        verified = verify_installed_version(
            slug="power", digest=digest, root=source_root, owner_uid=owner_uid
        )
        source = source_root / "power" / digest
        evidence_path = source / ".oam-install-evidence.json"
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        files = evidence["files"]
        if not isinstance(files, dict) or not files:
            raise RuntimeExportError("Missing source file inventory")
        target = target_parent / digest
        # A flock serializes official installer processes. Refuse even a
        # leftover symlink, file, or incomplete version directory.
        lock_path = target_parent / ".export.lock"
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            lock_stat = os.fstat(fd)
            if (not stat.S_ISREG(lock_stat.st_mode)
                    or lock_stat.st_uid != owner_uid
                    or lock_stat.st_nlink != 1
                    or stat.S_IMODE(lock_stat.st_mode) != 0o600):
                raise RuntimeExportError("Unsafe export lock")
            fcntl.flock(fd, fcntl.LOCK_EX)
            if target.exists() or target.is_symlink():
                raise RuntimeExportError("Runtime version already exported")
            temp = Path(tempfile.mkdtemp(prefix=".power-export-", dir=target_parent))
            os.chmod(temp, 0o700)
            for relative, expected in sorted(files.items()):
                # File names were already validated by M4d/1; validate again.
                parts = relative.split("/")
                if (not parts or any(part in ("", ".", "..") for part in parts)
                        or relative.startswith("/") or "\\" in relative):
                    raise RuntimeExportError("Unsafe runtime entry")
                dst = temp.joinpath(*parts)
                dst.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
                _safe_copy(source.joinpath(*parts), dst, expected, gid=module_gid)
            manifest_dst = temp / ".oam-install-evidence.json"
            _safe_copy(evidence_path, manifest_dst,
                       hashlib.sha256(evidence_path.read_bytes()).hexdigest(),
                       gid=module_gid)
            # All descendants must be root-owned and reachable by oam-power
            # while neither the service UID nor its group can change contents.
            for parent, directories, _ in os.walk(temp, topdown=False):
                for name in directories:
                    directory = Path(parent) / name
                    os.chown(directory, owner_uid, module_gid)
                    os.chmod(directory, 0o550)
            os.chown(temp, owner_uid, module_gid)
            os.chmod(temp, 0o550)
            os.rename(temp, target)  # target checked absent under lock
            temp = None
            parent_fd = os.open(target_parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(parent_fd)
            finally:
                os.close(parent_fd)
        finally:
            os.close(fd)
        return {
            "slug": "power", "digest": digest,
            "module_id": verified["module_id"],
            "path": str(target), "exported_files": len(files),
            "systemd_started": False, "hardware_dispatch": False,
        }
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise RuntimeExportError("Power runtime export rejected") from None
    finally:
        if temp is not None:
            shutil.rmtree(temp, ignore_errors=True)
