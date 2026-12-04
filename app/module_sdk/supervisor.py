"""Optional module service lifecycle, explicitly controlled by administrator.

This supervisor starts ONLY pre-provisioned, audited systemd units.
It never extracts ZIPs, executes package files, grants scopes or connects to
manufacturer APIs. It does not participate in ASIC or Telegram startup.
"""
from dataclasses import dataclass
import re
import subprocess

from module_sdk.manifest import SLUG_RE


class ModuleRuntimeError(ValueError):
    """Refused module service transition."""


@dataclass(frozen=True)
class ModuleServiceSnapshot:
    slug: str
    unit: str
    state: str
    active: bool
    runtime_eligible: bool


def _unit(slug):
    if (type(slug) is not str or len(slug) > 48
            or SLUG_RE.fullmatch(slug) is None):
        raise ModuleRuntimeError("Invalid module slug")
    return "openasicmanager-module-" + slug + ".service"


def _run(args, runner):
    result = runner(args, capture_output=True, text=True, timeout=15, check=False)
    if result.returncode != 0:
        raise ModuleRuntimeError("Module service check failed")
    return result.stdout.strip()


def _properties(unit, runner):
    raw = _run([
        "systemctl", "show", unit,
        "--property=LoadState,FragmentPath,User,Group,NoNewPrivileges,ProtectSystem,ProtectHome,PrivateTmp,MainPID",
    ], runner)
    data = {}
    for line in raw.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            if key in data:
                raise ModuleRuntimeError("Duplicate service property")
            data[key] = value
    expected = frozenset({
        "LoadState", "FragmentPath", "User", "Group", "NoNewPrivileges",
        "ProtectSystem", "ProtectHome", "PrivateTmp", "MainPID"
    })
    if set(data) != expected:
        raise ModuleRuntimeError("Incomplete module unit definition")
    return data


def inspect_service(slug, *, runner=subprocess.run):
    unit = _unit(slug)
    props = _properties(unit, runner)
    # This is only an eligibility check for an independently reviewed
    # trusted unit. It is not proof of package signature or code safety.
    expected_user = "oam-" + slug
    eligible = (
        props["LoadState"] == "loaded"
        and props["FragmentPath"] == "/etc/systemd/system/" + unit
        and props["User"] == expected_user
        and props["Group"] == expected_user
        and props["NoNewPrivileges"].lower() == "yes"
        and props["ProtectSystem"] == "strict"
        and props["ProtectHome"].lower() == "yes"
        and props["PrivateTmp"].lower() == "yes"
    )
    check = runner(["systemctl", "is-active", unit], capture_output=True,
                   text=True, timeout=15, check=False)
    if check.returncode not in (0, 3):
        raise ModuleRuntimeError("Cannot determine module service state")
    active = check.returncode == 0 and check.stdout.strip() == "active"
    return ModuleServiceSnapshot(
        slug=slug, unit=unit,
        state="active" if active else "inactive",
        active=active, runtime_eligible=eligible,
    )


def start_preprovisioned(slug, *, runner=subprocess.run, readiness=None):
    """Start a reviewed systemd unit; on failed health stop and report error.

    Caller must independently authorize admin request, verify signed package
    and check persisted module lifecycle state before calling this.
    """
    prior = inspect_service(slug, runner=runner)
    if not prior.runtime_eligible or prior.active:
        raise ModuleRuntimeError("Module service not eligible to start")
    try:
        _run(["systemctl", "start", prior.unit], runner)
        current = inspect_service(slug, runner=runner)
        if not current.active or not current.runtime_eligible:
            raise ModuleRuntimeError("Module failed service startup")
        if readiness is None or readiness(slug) is not True:
            raise ModuleRuntimeError("Module health not verified")
        return current
    except Exception:
        try:
            _run(["systemctl", "stop", prior.unit], runner)
        except Exception:
            pass
        raise ModuleRuntimeError("Module activation failed and stop attempted") from None


def stop_preprovisioned(slug, *, runner=subprocess.run):
    """Stop one pre-provisioned module; never stop Core, Tuya or Telegram."""
    prior = inspect_service(slug, runner=runner)
    if not prior.runtime_eligible:
        raise ModuleRuntimeError("Module unit not trusted")
    if prior.active:
        _run(["systemctl", "stop", prior.unit], runner)
    result = inspect_service(slug, runner=runner)
    if result.active:
        raise ModuleRuntimeError("Module still active after stop")
    return result
