"""Systemd lifecycle contract: exact unit allowlist and explicit rollback."""
from dataclasses import dataclass
import unittest

from module_sdk.supervisor import (
    ModuleRuntimeError, _unit, inspect_service, start_preprovisioned,
    stop_preprovisioned,
)


@dataclass
class Reply:
    stdout: str = ""
    returncode: int = 0


class MockSystemd:
    def __init__(self, *, slug="cameras", active=False, trusted=True,
                 start_succeeds=True, stop_succeeds=True):
        self.slug=slug
        self.active=active
        self.trusted=trusted
        self.start_succeeds=start_succeeds
        self.stop_succeeds=stop_succeeds
        self.calls=[]

    def __call__(self, args, **kwargs):
        self.calls.append(tuple(args))
        assert args[0]=="systemctl",args
        unit="openasicmanager-module-"+self.slug+".service"
        assert unit in args, args
        if args[1]=="show":
            data={
                "LoadState":"loaded",
                "FragmentPath":"/etc/systemd/system/"+unit,
                "User":"oam-"+self.slug if self.trusted else "root",
                "Group":"oam-"+self.slug if self.trusted else "root",
                "NoNewPrivileges":"yes",
                "ProtectSystem":"strict",
                "ProtectHome":"yes",
                "PrivateTmp":"yes",
                "MainPID":"12" if self.active else "0",
            }
            return Reply("".join(k+"="+v+"\n" for k,v in data.items()))
        if args[1]=="is-active":
            return Reply("active\n" if self.active else "inactive\n",
                         0 if self.active else 3)
        if args[1]=="start":
            if not self.start_succeeds:
                return Reply("FAILED",1)
            self.active=True
            return Reply()
        if args[1]=="stop":
            if not self.stop_succeeds:
                return Reply("FAILED",1)
            self.active=False
            return Reply()
        raise AssertionError(args)


class SupervisorTests(unittest.TestCase):
    def test_strict_unit_naming_cannot_target_core_services(self):
        for slug in ("../openasicmanager","openasicmanager.service",
                     "power/../core","cameras;reboot","", "UPPER"):
            with self.subTest(slug=slug),self.assertRaises(ModuleRuntimeError):
                _unit(slug)
        self.assertEqual(_unit("cameras"),
                         "openasicmanager-module-cameras.service")

    def test_inactive_unit_is_inspected_without_starting(self):
        fake=MockSystemd()
        item=inspect_service("cameras",runner=fake)
        self.assertTrue(item.runtime_eligible)
        self.assertFalse(item.active)
        self.assertFalse(any(c[1]=="start" for c in fake.calls))

    def test_only_preapproved_sandboxed_units_can_start(self):
        fake=MockSystemd(trusted=False)
        with self.assertRaisesRegex(ModuleRuntimeError,"not eligible"):
            start_preprovisioned("cameras",runner=fake,readiness=lambda x:True)
        self.assertFalse(any(c[1]=="start" for c in fake.calls))

    def test_start_requires_positive_health(self):
        fake=MockSystemd()
        result=start_preprovisioned(
            "cameras",runner=fake,readiness=lambda slug: slug=="cameras")
        self.assertTrue(result.active)
        self.assertEqual([x[1] for x in fake.calls if x[1] in ("start","stop")],
                         ["start"])

    def test_start_without_health_checker_rolls_back(self):
        fake=MockSystemd()
        with self.assertRaisesRegex(ModuleRuntimeError,"stop attempted"):
            start_preprovisioned("cameras",runner=fake)
        self.assertFalse(fake.active)
        self.assertEqual([x[1] for x in fake.calls if x[1] in ("start","stop")],
                         ["start","stop"])

    def test_failed_health_rolls_back(self):
        fake=MockSystemd()
        with self.assertRaises(ModuleRuntimeError):
            start_preprovisioned("cameras",runner=fake,readiness=lambda slug:False)
        self.assertFalse(fake.active)

    def test_running_services_are_not_started_twice(self):
        fake=MockSystemd(active=True)
        with self.assertRaises(ModuleRuntimeError):
            start_preprovisioned("cameras",runner=fake,readiness=lambda slug:True)
        self.assertNotIn("start",[c[1] for c in fake.calls])

    def test_stop_one_module_only(self):
        fake=MockSystemd(active=True)
        result=stop_preprovisioned("cameras",runner=fake)
        self.assertFalse(result.active)
        self.assertEqual([x[1] for x in fake.calls if x[1] in ("start","stop")],
                         ["stop"])

    def test_untrusted_running_unit_refuses_stop(self):
        fake=MockSystemd(active=True,trusted=False)
        with self.assertRaisesRegex(ModuleRuntimeError,"not trusted"):
            stop_preprovisioned("cameras",runner=fake)
        self.assertTrue(fake.active)


if __name__=="__main__":
    unittest.main()
