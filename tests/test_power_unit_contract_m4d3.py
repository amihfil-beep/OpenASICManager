"""M4d/3 unit policy tests: read-only systemctl inspection only."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from module_sdk.power_unit_contract import (
    PROPERTIES, UNIT, EXPECTED_USER, RUNTIME_PREFIX,
    PowerUnitContractError, inspect_power_unit, require_stopped_and_pinned,
)

DIGEST = "a" * 64
ENTRY = RUNTIME_PREFIX + DIGEST + "/main.py"


def systemd_data(**changes):
    values = {
        "LoadState": "loaded",
        "FragmentPath": "/etc/systemd/system/" + UNIT,
        "User": EXPECTED_USER,
        "Group": EXPECTED_USER,
        "ExecStart": "/usr/bin/python3 -I " + ENTRY,
        "NoNewPrivileges": "yes", "ProtectSystem": "strict",
        "ProtectHome": "yes", "PrivateTmp": "yes",
        "PrivateDevices": "yes", "RestrictSUIDSGID": "yes",
        "LockPersonality": "yes", "RestrictRealtime": "yes",
        "CapabilityBoundingSet": "", "AmbientCapabilities": "",
        "WorkingDirectory": "/", "Restart": "no", "MainPID": "0",
    }
    values.update(changes)
    return "\n".join(k + "=" + values[k] for k in PROPERTIES)


def mock_runner(output=None, active=False):
    data = output if output is not None else systemd_data()

    def run(args, **kw):
        if args[:2] == ["systemctl", "show"]:
            return SimpleNamespace(returncode=0, stdout=data)
        if args == ["systemctl", "is-active", UNIT]:
            return SimpleNamespace(returncode=0 if active else 3,
                                   stdout="active\n" if active else "inactive\n")
        raise AssertionError("Unexpected action: " + repr(args))

    return Mock(side_effect=run)


class PowerUnitContractTests(unittest.TestCase):
    def test_exact_pinned_stopped_unit_is_eligible(self):
        runner = mock_runner()
        snapshot = require_stopped_and_pinned(digest=DIGEST, runner=runner)
        self.assertTrue(snapshot.eligible)
        self.assertFalse(snapshot.active)
        self.assertEqual(snapshot.pinned_entrypoint, ENTRY)
        self.assertEqual(runner.call_count, 2)

    def test_active_service_fenced(self):
        with self.assertRaises(PowerUnitContractError):
            require_stopped_and_pinned(digest=DIGEST, runner=mock_runner(active=True))

    def test_unpinned_digest_fenced(self):
        with self.assertRaises(PowerUnitContractError):
            require_stopped_and_pinned(
                digest=DIGEST,
                runner=mock_runner(systemd_data(
                    ExecStart="/usr/bin/python3 -I " +
                    RUNTIME_PREFIX + "b" * 64 + "/main.py")),
            )

    def test_root_service_fenced(self):
        with self.assertRaises(PowerUnitContractError):
            require_stopped_and_pinned(digest=DIGEST,
                runner=mock_runner(systemd_data(User="root")))

    def test_weak_sandbox_fenced(self):
        with self.assertRaises(PowerUnitContractError):
            require_stopped_and_pinned(digest=DIGEST,
                runner=mock_runner(systemd_data(ProtectSystem="full")))

    def test_restart_policy_fenced(self):
        with self.assertRaises(PowerUnitContractError):
            require_stopped_and_pinned(digest=DIGEST,
                runner=mock_runner(systemd_data(Restart="always")))

    def test_extra_execstart_command_fenced(self):
        injected = systemd_data(ExecStart=(
            "argv[]=/usr/bin/python3 -I " + ENTRY +
            " ; argv[]=/usr/bin/python3 -c dangerous ;"))
        with self.assertRaises(PowerUnitContractError):
            require_stopped_and_pinned(digest=DIGEST,
                                      runner=mock_runner(injected))

    def test_stale_main_pid_fenced(self):
        with self.assertRaises(PowerUnitContractError):
            require_stopped_and_pinned(digest=DIGEST,
                runner=mock_runner(systemd_data(MainPID="4242")))

    def test_running_service_can_be_inspected_but_not_stopped_preflight(self):
        runner = mock_runner(systemd_data(MainPID="4242"), active=True)
        status = inspect_power_unit(digest=DIGEST, runner=runner)
        self.assertTrue(status.eligible)
        self.assertTrue(status.active)
        self.assertEqual(status.main_pid, 4242)
        with self.assertRaises(PowerUnitContractError):
            require_stopped_and_pinned(digest=DIGEST, runner=runner)

    def test_stopped_service_with_orphan_pid_rejected(self):
        with self.assertRaises(PowerUnitContractError):
            require_stopped_and_pinned(digest=DIGEST,
                runner=mock_runner(systemd_data(MainPID="4242"), active=False))

    def test_incomplete_properties_rejected(self):
        lines = systemd_data().splitlines()
        runner = mock_runner("\n".join(lines[:-1]))
        with self.assertRaises(PowerUnitContractError):
            inspect_power_unit(digest=DIGEST, runner=runner)

    def test_duplicate_properties_rejected(self):
        runner = mock_runner(systemd_data() + "\nUser=root")
        with self.assertRaises(PowerUnitContractError):
            inspect_power_unit(digest=DIGEST, runner=runner)

    def test_invalid_digest_rejected_without_systemctl(self):
        runner = mock_runner()
        with self.assertRaises(PowerUnitContractError):
            inspect_power_unit(digest="../bad", runner=runner)
        runner.assert_not_called()


if __name__ == "__main__":
    unittest.main()
