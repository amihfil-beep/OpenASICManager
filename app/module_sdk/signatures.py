"""Detached Ed25519 trust verification for module ZIP packages.

Trust is explicit and stored outside the module. Inspecting/signing a
package never executes its content and never grants device permissions.
"""
import base64
import binascii
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from module_sdk.package import inspect_package, InvalidModulePackage


TRUST_PATH = "/etc/openasicmanager/module-publishers.json"
MAX_TRUST_BYTES = 16_384
MAX_SIGNATURE_BYTES = 2_048
PUBLISHER_ID = re.compile(r"[a-z][a-z0-9]*(?:[.-][a-z0-9]+){1,15}\Z")
FINGERPRINT_PREFIX = "sha256:"
SIGNATURE_SCHEMA = 1


class ModuleTrustError(ValueError):
    """Sanitized publisher or package trust failure."""


@dataclass(frozen=True)
class VerifiedModulePackage:
    module_id: str
    slug: str
    version: str
    package_sha256: str
    publisher: str
    publisher_key_sha256: str
    verified: bool = True
    executable: bool = False


def _unique_json(raw):
    def pairs(items):
        data = {}
        for key, value in items:
            if key in data:
                raise ModuleTrustError("Duplicate trust JSON key")
            data[key] = value
        return data
    return json.loads(raw, object_pairs_hook=pairs)


def _b64(value, size):
    if type(value) is not str or len(value) > 160:
        raise ModuleTrustError("Invalid Ed25519 key or signature")
    try:
        result = base64.b64decode(value.encode("ascii"), validate=True)
    except (UnicodeError, ValueError, binascii.Error):
        raise ModuleTrustError("Invalid Ed25519 key or signature") from None
    if len(result) != size:
        raise ModuleTrustError("Invalid Ed25519 key or signature")
    return result


def _read_owner_only_json(path, *, max_bytes, owner_uid):
    path = Path(path)
    try:
        metadata = path.lstat()
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != owner_uid
                or stat.S_IMODE(metadata.st_mode) != 0o600
                or metadata.st_nlink != 1 or path.is_symlink()
                or not 0 < metadata.st_size <= max_bytes):
            raise ModuleTrustError("Untrusted local trust file")
        with path.open("rb") as stream:
            raw = stream.read(max_bytes + 1)
        if not raw or len(raw) > max_bytes:
            raise ModuleTrustError("Untrusted local trust file")
        return _unique_json(raw.decode("utf-8"))
    except (OSError, UnicodeError, ValueError):
        raise ModuleTrustError("Cannot load trusted publisher configuration") from None


def load_publishers(path=TRUST_PATH, *, owner_uid=0):
    """Return admin-controlled publisher keys. Not writable by extensions."""
    raw = _read_owner_only_json(path, max_bytes=MAX_TRUST_BYTES,
                                owner_uid=owner_uid)
    if type(raw) is not dict or set(raw) != {"schema", "publishers"}:
        raise ModuleTrustError("Invalid trusted publisher schema")
    if type(raw["schema"]) is not int or raw["schema"] != 1:
        raise ModuleTrustError("Invalid trusted publisher schema")
    entries = raw["publishers"]
    if type(entries) is not list or not 1 <= len(entries) <= 64:
        raise ModuleTrustError("Invalid trusted publisher list")
    result = {}
    for entry in entries:
        if type(entry) is not dict or set(entry) != {
            "id", "public_key", "module_ids"
        }:
            raise ModuleTrustError("Invalid publisher entry")
        name = entry["id"]
        if (type(name) is not str or PUBLISHER_ID.fullmatch(name) is None
                or len(name) > 128 or name in result):
            raise ModuleTrustError("Duplicate or invalid publisher")
        key = _b64(entry["public_key"], 32)
        ids = entry["module_ids"]
        if (type(ids) is not list or not 1 <= len(ids) <= 64
                or any(type(i) is not str or len(i) > 128 for i in ids)
                or len(ids) != len(set(ids))):
            raise ModuleTrustError("Invalid publisher module allowlist")
        result[name] = (key, frozenset(ids))
    return result


def signed_payload(*, publisher, module_id, package_sha256):
    """Stable domain-separated bytes; prevents cross-purpose signatures."""
    if (type(package_sha256) is not str or len(package_sha256) != 64
            or any(c not in "0123456789abcdef" for c in package_sha256)):
        raise ModuleTrustError("Invalid signed digest")
    if (type(publisher) is not str or PUBLISHER_ID.fullmatch(publisher) is None
            or type(module_id) is not str or not module_id):
        raise ModuleTrustError("Invalid signing identity")
    return (
        "OpenASICManager Module Package Signature v1\n" +
        publisher + "\n" + module_id + "\n" + package_sha256 + "\n"
    ).encode("ascii")


def verify_signed_package(package_path, signature_path, *,
                          trust_path=TRUST_PATH, trust_owner_uid=0):
    """Verify whole ZIP with publisher-specific module authorization.

    Does not install/extract, change registry, grant scopes, or execute code.
    """
    inspected = inspect_package(package_path)
    signature_doc = _read_owner_only_json(
        signature_path, max_bytes=MAX_SIGNATURE_BYTES,
        owner_uid=trust_owner_uid,
    )
    if (type(signature_doc) is not dict
            or set(signature_doc) != {"schema", "publisher", "module_id",
                                     "sha256", "signature"}
            or type(signature_doc["schema"]) is not int
            or signature_doc["schema"] != SIGNATURE_SCHEMA):
        raise ModuleTrustError("Invalid module signature document")
    if (signature_doc["module_id"] != inspected.module_id
            or signature_doc["sha256"] != inspected.sha256):
        raise ModuleTrustError("Signed package identity mismatch")
    publisher = signature_doc["publisher"]
    trusted = load_publishers(trust_path, owner_uid=trust_owner_uid)
    if type(publisher) is not str or publisher not in trusted:
        raise ModuleTrustError("Publisher not trusted")
    key, authorized_ids = trusted[publisher]
    if inspected.module_id not in authorized_ids:
        raise ModuleTrustError("Publisher cannot sign requested module ID")
    signature = _b64(signature_doc["signature"], 64)
    payload = signed_payload(
        publisher=publisher, module_id=inspected.module_id,
        package_sha256=inspected.sha256,
    )
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(signature, payload)
    except (InvalidSignature, ValueError):
        raise ModuleTrustError("Package signature verification failed") from None
    import hashlib
    return VerifiedModulePackage(
        module_id=inspected.module_id, slug=inspected.slug,
        version=inspected.version, package_sha256=inspected.sha256,
        publisher=publisher,
        publisher_key_sha256=hashlib.sha256(key).hexdigest(),
    )
