"""Tuya Cloud read-only prototype.

Only GET token and GET status APIs are implemented. The module has no
electrical switching, scheduler, POST, or device configuration operations.
Secrets and access tokens are never recorded or returned in diagnostics.
"""

import hashlib
import hmac
import json
import re
import time
import uuid
from urllib import error as urlerror
from urllib import request as urlrequest


ENDPOINTS = {
    "central-europe": "https://openapi.tuyaeu.com",
    "western-europe": "https://openapi-weaz.tuyaeu.com",
    "western-us": "https://openapi.tuyaus.com",
    "eastern-us": "https://openapi-ueaz.tuyaus.com",
    "china": "https://openapi.tuyacn.com",
    "india": "https://openapi.tuyain.com",
    "singapore": "https://openapi-sg.iotbing.com",
}
TOKEN_PATH = "/v1.0/token?grant_type=1"
STATUS_PATH_PREFIX = "/v1.0/iot-03/devices/"
STATUS_PATH_SUFFIX = "/status"
BULK_STATUS_PATH = "/v1.0/iot-03/devices/status"
SPECIFICATION_PATH_SUFFIX = "/specification"
FUNCTIONS_PATH_SUFFIX = "/functions"
EMPTY_BODY_SHA256 = hashlib.sha256(b"").hexdigest()
_DEVICE_ID_RE = re.compile(r"[A-Za-z0-9_-]{6,128}\Z")
_DP_CODE_RE = re.compile(r"[a-zA-Z0-9_]{1,80}\Z")


class TuyaCloudError(RuntimeError):
    """Sanitized error that never exposes credentials or response payloads."""


def sign_get(access_id, access_secret, path_and_query, timestamp_ms, nonce, token=""):
    """Build Tuya HMAC-SHA256 signature for an empty-body GET request."""
    if not path_and_query.startswith("/") or "#" in path_and_query:
        raise ValueError("Invalid Tuya GET path")
    canonical = "GET\n" + EMPTY_BODY_SHA256 + "\n\n" + path_and_query
    plain = (access_id + token + str(timestamp_ms) + nonce + canonical).encode("utf-8")
    return hmac.new(
        access_secret.encode("utf-8"),
        plain,
        hashlib.sha256,
    ).hexdigest().upper()


def validate_device_id(value):
    if not isinstance(value, str) or not _DEVICE_ID_RE.fullmatch(value):
        raise ValueError("Invalid Tuya device ID")
    return value


def normalized_status(status):
    """Return only DP code/types and safe primitive values (unscaled)."""
    if not isinstance(status, list):
        raise TuyaCloudError("Unexpected device status structure")
    rows = []
    for item in status[:128]:
        if not isinstance(item, dict):
            continue
        code = item.get("code")
        if not isinstance(code, str) or not _DP_CODE_RE.fullmatch(code):
            continue
        value = item.get("value")
        if isinstance(value, bool):
            shown = value
            kind = "boolean"
        elif type(value) in (int, float):
            # Reject NaN and infinity; these are not valid measurements.
            if isinstance(value, float) and not (-float("inf") < value < float("inf")):
                shown = None
                kind = "invalid_number"
            else:
                shown = value
                kind = "number_unscaled"
        elif value is None:
            shown = None
            kind = "null"
        elif isinstance(value, str):
            shown = None
            kind = "string_masked"
        else:
            shown = None
            kind = "complex_masked"
        rows.append({"code": code, "type": kind, "value": shown})
    return rows


def normalized_specification(specification):
    """Emit only verified, constrained status DP units/scales.

    Ignore the Tuya functions (command schema) entirely: never create
    control UI or electrical actions from a metadata discovery request.
    """
    if not isinstance(specification, dict):
        raise TuyaCloudError("Unexpected device specification structure")
    statuses = specification.get("status")
    if not isinstance(statuses, list):
        raise TuyaCloudError("Tuya device status specification is unavailable")
    rows = []
    for item in statuses[:128]:
        if not isinstance(item, dict):
            continue
        code = item.get("code")
        if not isinstance(code, str) or not _DP_CODE_RE.fullmatch(code):
            continue
        raw_values = item.get("values", "{}")
        if isinstance(raw_values, dict):
            values = raw_values
        elif isinstance(raw_values, str) and len(raw_values) < 8192:
            try:
                values = json.loads(raw_values)
            except json.JSONDecodeError:
                values = {}
        else:
            values = {}
        if not isinstance(values, dict):
            values = {}

        raw_scale = values.get("scale")
        scale = (
            raw_scale
            if type(raw_scale) is int and 0 <= raw_scale <= 9
            else None
        )
        raw_unit = values.get("unit")
        unit = (
            raw_unit
            if isinstance(raw_unit, str)
            and re.fullmatch(r"[a-zA-Z0-9°/%·²³]{1,24}", raw_unit)
            else None
        )
        data_type = item.get("type")
        if not isinstance(data_type, str) or not re.fullmatch(
            r"[A-Za-z0-9_-]{1,32}", data_type
        ):
            data_type = None
        rows.append({
            "code": code,
            "data_type": data_type,
            "scale": scale,
            "unit": unit,
        })
    return rows



def normalized_control_functions(payload):
    """Report only safe capability codes/types, not control payloads.

    A GET /functions does not authorize actual electrical operation.
    Values, names and descriptions are deliberately discarded.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("functions"), list):
        raise TuyaCloudError("Unexpected device functions structure")
    functions = payload["functions"]
    if len(functions) > 128:
        raise TuyaCloudError("Too many device functions")
    seen = set()
    result = []
    for item in functions:
        if not isinstance(item, dict):
            raise TuyaCloudError("Unexpected device function entry")
        code = item.get("code")
        data_type = item.get("type")
        if not isinstance(code, str) or not _DP_CODE_RE.fullmatch(code):
            raise TuyaCloudError("Invalid Tuya function code")
        if code in seen:
            raise TuyaCloudError("Duplicate Tuya function code")
        seen.add(code)
        # Tuya documents standard Boolean device functions with type Boolean.
        result.append({
            "code": code,
            "boolean": data_type == "Boolean",
        })
    return result


class ReadOnlyTuyaCloud:
    """Strictly bounded GET-only Tuya API for one-device acceptance checks."""

    def __init__(self, region, access_id, access_secret, *, request_json=None):
        if region not in ENDPOINTS:
            raise ValueError("Unrecognized Tuya data center")
        if not isinstance(access_id, str) or not access_id.strip():
            raise ValueError("Access ID is required")
        if not isinstance(access_secret, str) or not access_secret.strip():
            raise ValueError("Access Secret is required")
        self.endpoint = ENDPOINTS[region]
        self._id = access_id.strip()
        self._secret = access_secret.strip()
        self._request_json = request_json or self._default_request_json

    @staticmethod
    def _default_request_json(url, headers):
        # TLS verification is on by default. No redirects to arbitrary hosts.
        class SameHostRedirect(urlrequest.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                raise TuyaCloudError("Unexpected redirect blocked")
        opener = urlrequest.build_opener(SameHostRedirect())
        request = urlrequest.Request(
            url, method="GET", headers=headers,
        )
        try:
            with opener.open(request, timeout=8) as response:
                raw = response.read(262145)
        except (urlerror.HTTPError, urlerror.URLError, TimeoutError, OSError):
            raise TuyaCloudError("Cloud request failed (HTTPS or connectivity)") from None
        if len(raw) > 262144:
            raise TuyaCloudError("Cloud response exceeds size limit")
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            raise TuyaCloudError("Invalid cloud JSON response") from None
        return parsed

    def _get(self, path_and_query, token=""):
        timestamp = str(int(time.time() * 1000))
        nonce = uuid.uuid4().hex
        sign = sign_get(
            self._id, self._secret, path_and_query, timestamp, nonce, token
        )
        headers = {
            "client_id": self._id,
            "t": timestamp,
            "nonce": nonce,
            "sign_method": "HMAC-SHA256",
            "sign": sign,
            "Accept": "application/json",
        }
        if token:
            headers["access_token"] = token
        response = self._request_json(self.endpoint + path_and_query, headers)
        if not isinstance(response, dict):
            raise TuyaCloudError("Unexpected Tuya cloud response")
        if response.get("success") is not True:
            # No untrusted API messages: they may contain identifiers.
            code = response.get("code")
            if isinstance(code, (int, str)) and re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", str(code)):
                raise TuyaCloudError("Tuya API rejected request (code " + str(code) + ")")
            raise TuyaCloudError("Tuya API rejected request")
        return response.get("result")

    def get_token(self):
        token_result = self._get(TOKEN_PATH)
        if not isinstance(token_result, dict):
            raise TuyaCloudError("No cloud token result")
        token = token_result.get("access_token")
        if not isinstance(token, str) or not token:
            raise TuyaCloudError("Access token missing")
        return token

    def get_device_status(self, device_id, *, token=None):
        """Read one device, optionally reusing a previously acquired token."""
        device_id = validate_device_id(device_id)
        if token is None:
            token = self.get_token()
        if not isinstance(token, str) or not token:
            raise ValueError("Access token is required")
        path = STATUS_PATH_PREFIX + device_id + STATUS_PATH_SUFFIX
        return normalized_status(self._get(path, token=token))

    def get_device_specification(self, device_id, *, token=None):
        """Read only device status codes and unit scales; reuse token if set."""
        device_id = validate_device_id(device_id)
        if token is None:
            token = self.get_token()
        if not isinstance(token, str) or not token:
            raise ValueError("Access token is required")
        path = STATUS_PATH_PREFIX + device_id + SPECIFICATION_PATH_SUFFIX
        return normalized_specification(self._get(path, token=token))

    def get_device_functions(self, device_id, *, token=None):
        """Read only declared control capabilities; never send commands."""
        device_id = validate_device_id(device_id)
        if token is None:
            token = self.get_token()
        if not isinstance(token, str) or not token:
            raise ValueError("Access token is required")
        path = STATUS_PATH_PREFIX + device_id + FUNCTIONS_PATH_SUFFIX
        return normalized_control_functions(self._get(path, token=token))

    def get_bulk_status(self, device_ids):
        """For future 30-device reads: two batches, at most 20 per request."""
        if not isinstance(device_ids, (list, tuple)) or not 1 <= len(device_ids) <= 20:
            raise ValueError("Batch must contain 1..20 devices")
        ids = [validate_device_id(value) for value in device_ids]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate Tuya device IDs")
        token = self.get_token()
        # Tuya documents comma-separated IDs as a literal query value.
        # Preserve commas in the signed URL AND transmitted URL; urlencode
        # would turn them into %2C, changing the canonical signed request.
        # Device IDs were restricted to safe ASCII by validate_device_id.
        path = BULK_STATUS_PATH + "?device_ids=" + ",".join(ids)
        result = self._get(path, token=token)
        if not isinstance(result, list):
            raise TuyaCloudError("Unexpected bulk status response")
        by_id = {}
        for record in result:
            if not isinstance(record, dict) or record.get("id") not in ids:
                continue
            by_id[record["id"]] = normalized_status(record.get("status"))
        return by_id
