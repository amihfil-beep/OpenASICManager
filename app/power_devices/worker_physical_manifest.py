"""Strict worker-only physical circuit manifest for future supervised acceptance.

The manifest is an OPERATOR-ENTERED inventory, NOT physical proof. Loading it
never grants authorization to dispatch electricity. Device identifiers and
ASIC membership MUST NOT be sent to a browser or accepted from IPC JSON.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat


MANIFEST_PATH = "/etc/openasicmanager-power/circuits.json"
_LABEL = re.compile(r"1\.(?:[1-9]|[12][0-9]|30)\Z")
_DEVICE = re.compile(r"[A-Za-z0-9_-]{6,128}\Z")
_PERSON = re.compile(r"[A-Za-z0-9 ._@-]{3,80}\Z")
_MAX_BYTES = 32768


class PhysicalManifestError(RuntimeError):
    """No trusted physical mapping available; electrical control is denied."""


@dataclass(frozen=True)
class CircuitMapping:
    label: str
    tuya_device_id: str
    switch_code: str
    miner_ids: tuple[int, ...]
    recorded_by: str
    recorded_at: int
    manual_recovery_ref: str
    # A locally configured manifest does not prove that the wiring matches.
    physical_verified: bool = False


def _check_file(path):
    item = Path(path)
    try:
        folder = item.parent.lstat()
        file_info = item.lstat()
        if (
            not stat.S_ISDIR(folder.st_mode)
            or stat.S_ISLNK(folder.st_mode)
            or folder.st_uid != os.geteuid()
            or stat.S_IMODE(folder.st_mode) != 0o700
            or not stat.S_ISREG(file_info.st_mode)
            or stat.S_ISLNK(file_info.st_mode)
            or file_info.st_uid != os.geteuid()
            or stat.S_IMODE(file_info.st_mode) != 0o600
            or file_info.st_nlink != 1
            or file_info.st_size > _MAX_BYTES
        ):
            raise PhysicalManifestError("Physical manifest is not private")
        descriptor = os.open(item, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            if os.fstat(descriptor).st_ino != file_info.st_ino:
                raise PhysicalManifestError("Physical manifest changed during open")
            payload = os.read(descriptor, _MAX_BYTES + 1)
        finally:
            os.close(descriptor)
        if len(payload) > _MAX_BYTES:
            raise PhysicalManifestError("Physical manifest too large")
        return payload
    except PhysicalManifestError:
        raise
    except OSError:
        raise PhysicalManifestError("Physical manifest unavailable") from None


def load_circuit_manifest(path=MANIFEST_PATH):
    """Load exact-shape, nonempty, unique circuit inventory from worker disk."""
    try:
        raw = json.loads(_check_file(path).decode("utf-8"))
    except (ValueError, UnicodeError):
        raise PhysicalManifestError("Invalid physical manifest") from None
    if (type(raw) is not dict or set(raw) != {"schema", "circuits"}
            or type(raw["schema"]) is not int or raw["schema"] != 1):
        raise PhysicalManifestError("Unsupported physical manifest")
    rows = raw["circuits"]
    if type(rows) is not list or not 1 <= len(rows) <= 30:
        raise PhysicalManifestError("Invalid physical circuit count")
    result = {}
    seen_devices = set()
    seen_miners = set()
    for item in rows:
        if type(item) is not dict or set(item) != {
            "label", "tuya_device_id", "switch_code", "miner_ids",
            "recorded_by", "recorded_at", "manual_recovery_ref",
        }:
            raise PhysicalManifestError("Invalid physical circuit structure")
        label = item["label"]
        device = item["tuya_device_id"]
        ids = item["miner_ids"]
        recorder = item["recorded_by"]
        recovery = item["manual_recovery_ref"]
        if (
            type(label) is not str or _LABEL.fullmatch(label) is None
            or type(device) is not str or _DEVICE.fullmatch(device) is None
            or item["switch_code"] != "switch"
            or type(ids) is not list or not 1 <= len(ids) <= 64
            or any(type(n) is not int or n <= 0 for n in ids)
            or len(set(ids)) != len(ids)
            or type(recorder) is not str or _PERSON.fullmatch(recorder) is None
            or type(item["recorded_at"]) is not int or item["recorded_at"] <= 0
            or type(recovery) is not str
            or not 8 <= len(recovery) <= 120
            or any(ord(char) < 32 for char in recovery)
        ):
            raise PhysicalManifestError("Invalid physical circuit mapping")
        if (
            label in result or device in seen_devices
            or seen_miners.intersection(ids)
        ):
            raise PhysicalManifestError("Physical mapping conflict")
        result[label] = CircuitMapping(
            label=label, tuya_device_id=device, switch_code="switch",
            miner_ids=tuple(sorted(ids)), recorded_by=recorder,
            recorded_at=item["recorded_at"],
            manual_recovery_ref=recovery,
        )
        seen_devices.add(device)
        seen_miners.update(ids)
    return result


def mapping_fingerprint(circuit):
    """Audit the locally recorded mapping without displaying device IDs."""
    if type(circuit) is not CircuitMapping:
        raise PhysicalManifestError("Invalid circuit mapping")
    canonical = json.dumps({
        "label": circuit.label,
        "tuya_device_id": circuit.tuya_device_id,
        "switch_code": circuit.switch_code,
        "miner_ids": circuit.miner_ids,
        "recorded_by": circuit.recorded_by,
        "recorded_at": circuit.recorded_at,
        "manual_recovery_ref": circuit.manual_recovery_ref,
    }, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return hashlib.sha256(canonical).hexdigest()


__all__ = (
    "CircuitMapping", "PhysicalManifestError", "load_circuit_manifest",
    "mapping_fingerprint",
)
