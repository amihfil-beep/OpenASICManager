"""M4d/3: read-only systemd contract for an immutable Power release.

No unit files are written; no systemctl start/stop/restart is invoked.
A successful inspection is not an activation authorization.
"""
from dataclasses import dataclass
import re
import subprocess

from module_sdk.runtime_binding import SHA256

UNIT = "openasicmanager-module-power.service"
EXPECTED_USER = "oam-power"
RUNTIME_PREFIX = "/opt/openasicmanager/module-exec/power/"
PROPERTIES = (
    "LoadState", "FragmentPath", "User", "Group", "ExecStart",
    "NoNewPrivileges", "ProtectSystem", "ProtectHome", "PrivateTmp",
    "PrivateDevices", "RestrictSUIDSGID", "LockPersonality",
    "RestrictRealtime", "CapabilityBoundingSet", "AmbientCapabilities",
    "WorkingDirectory", "Restart", "MainPID"
)


class PowerUnitContractError(ValueError):
    """Power systemd contract not demonstrated."""


@dataclass(frozen=True)
class PowerUnitSnapshot:
    digest: str
    unit: str
    active: bool
    pinned_entrypoint: str
    eligible: bool
    main_pid: int


def _properties(stdout):
    data = {}
    for item in stdout.splitlines():
        if "=" not in item:
            raise PowerUnitContractError("Malformed systemd property output")
        key, value = item.split("=", 1)
        if key in data:
            raise PowerUnitContractError("Duplicate systemd property")
        data[key] = value
    if set(data) != set(PROPERTIES):
        raise PowerUnitContractError("Incomplete systemd property result")
    return data


def inspect_power_unit(*, digest, runner=subprocess.run):
    """Verify an exact digest-pinned pre-provisioned unit, read-only.

    The ExecStart property may include systemd's runtime metadata; require
    the exact literal absolute entrypoint inside it. The systemd unit alone
    does not establish file authenticity or publisher trust.
    """
    if type(digest) is not str or SHA256.fullmatch(digest) is None:
        raise PowerUnitContractError("Invalid signed release digest")
    result = runner(
        ["systemctl", "show", UNIT,
         "--property=" + ",".join(PROPERTIES)],
        capture_output=True, text=True, timeout=15, check=False,
    )
    if result.returncode != 0:
        raise PowerUnitContractError("Cannot inspect Power unit")
    p = _properties(result.stdout)
    entry = RUNTIME_PREFIX + digest + "/main.py"
    # ExecStart is systemd serialized metadata, not necessarily a simple
    # command line: require precisely the expected argv as a token boundary.
    # This still requires inspection of the deployed unit file itself.
    expected = "/usr/bin/python3 -I " + entry
    command = p["ExecStart"]
    # Prevent accepting a second ExecStart command or extra argv tokens.
    found = (command == expected or (
        command.startswith("{ path=/usr/bin/python3 ; argv[]=" + expected + " ;")
        and command.count("argv[]=") == 1
        and command.count("{") == 1
        and command.count("}") == 1
        and command.endswith(" }")
    ))
    flags = {
        "NoNewPrivileges": "yes", "ProtectSystem": "strict",
        "ProtectHome": "yes", "PrivateTmp": "yes",
        "PrivateDevices": "yes", "RestrictSUIDSGID": "yes",
        "LockPersonality": "yes", "RestrictRealtime": "yes",
        "CapabilityBoundingSet": "", "AmbientCapabilities": "",
        "Restart": "no",
    }
    eligible = (
        p["LoadState"] == "loaded"
        and p["FragmentPath"] == "/etc/systemd/system/" + UNIT
        and p["User"] == EXPECTED_USER
        and p["Group"] == EXPECTED_USER
        and p["WorkingDirectory"] == "/"
        and p["MainPID"].isdigit()
        and found
        and all(p[k].lower() == v for k, v in flags.items())
    )
    active_check = runner(
        ["systemctl", "is-active", UNIT],
        capture_output=True, text=True, timeout=15, check=False,
    )
    if active_check.returncode not in (0, 3):
        raise PowerUnitContractError("Cannot determine Power service state")
    active = (active_check.returncode == 0
              and active_check.stdout.strip() == "active")
    if active and int(p["MainPID"]) == 0:
        raise PowerUnitContractError("Active Power service has no main process")
    return PowerUnitSnapshot(
        digest=digest, unit=UNIT, active=active,
        pinned_entrypoint=entry, eligible=eligible,
        main_pid=int(p["MainPID"])
    )


def require_stopped_and_pinned(*, digest, runner=subprocess.run):
    """Refuse an active, unrecognized, or unpinned service before changes."""
    status = inspect_power_unit(digest=digest, runner=runner)
    if status.active or not status.eligible or status.main_pid != 0:
        raise PowerUnitContractError("Power module not stopped or untrusted")
    return status
