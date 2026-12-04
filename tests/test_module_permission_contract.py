"""Module API deny-by-default contract; no real service or network."""
import copy
import json
from pathlib import Path
import unittest

from module_sdk.permissions import authorize_module_call

ROOT=Path(__file__).resolve().parents[1]
POWER=json.loads((ROOT/"docs/architecture/examples/power.module.json").read_text(
    encoding="utf-8"
))
CAMERAS=json.loads((ROOT/"docs/architecture/examples/cameras.module.json").read_text(
    encoding="utf-8"
))


class PermissionTests(unittest.TestCase):
    def decision(self,manifest=POWER,**overrides):
        args={
            "manifest":manifest,
            "module_id":manifest["id"],
            "module_state":"ENABLED",
            "granted_scopes":["miners.read","power.circuits.read",
                              "power.circuits.switch","events.publish"],
            "requested_scope":"power.circuits.read",
            "authenticated_peer":True,
            "authenticated_user":"asicadmin",
            "user_is_admin":True,
            "explicit_confirmation":True,
        }
        args.update(overrides)
        return authorize_module_call(**args)

    def test_allowed_read_is_declared_and_granted(self):
        self.assertTrue(self.decision().allowed)

    def test_disabled_module_has_no_access(self):
        for state in ("INSTALLED_DISABLED","DISABLED","UNHEALTHY",None):
            with self.subTest(state=state):
                d=self.decision(module_state=state)
                self.assertFalse(d.allowed)
                self.assertEqual(d.reason,"MODULE_NOT_ENABLED")

    def test_unverified_transport_peer_denied(self):
        self.assertEqual(self.decision(authenticated_peer=False).reason,
                         "UNVERIFIED_MODULE_PEER")

    def test_camera_module_cannot_operate_power(self):
        d=self.decision(CAMERAS,granted_scopes=["cameras.read"],
                        requested_scope="power.circuits.switch")
        self.assertFalse(d.allowed)
        self.assertEqual(d.reason,"SCOPE_NOT_DECLARED")

    def test_manifest_request_not_sufficient_to_grant(self):
        d=self.decision(granted_scopes=["miners.read"],
                        requested_scope="power.circuits.switch")
        self.assertFalse(d.allowed)
        self.assertEqual(d.reason,"SCOPE_NOT_GRANTED")

    def test_module_identity_cannot_be_spoofed(self):
        self.assertEqual(self.decision(module_id="com.example.cameras").reason,
                         "MODULE_IDENTITY_MISMATCH")

    def test_write_needs_authenticated_human_and_confirmation(self):
        for options,reason in (
            ({"authenticated_user":"engineer"},"HUMAN_NOT_AUTHORIZED"),
            ({"authenticated_user":None},"HUMAN_NOT_AUTHORIZED"),
            ({"user_is_admin":False},"HUMAN_NOT_AUTHORIZED"),
            ({"explicit_confirmation":False},"CONFIRMATION_REQUIRED"),
        ):
            with self.subTest(options=options):
                d=self.decision(requested_scope="power.circuits.switch",**options)
                self.assertFalse(d.allowed)
                self.assertEqual(d.reason,reason)

    def test_undeclared_extra_grant_is_invalid(self):
        d=self.decision(granted_scopes=["miners.read","core.db.root"])
        self.assertFalse(d.allowed)
        self.assertEqual(d.reason,"INVALID_GRANTS")

    def test_unknown_scope_denied(self):
        self.assertEqual(
            self.decision(requested_scope="core.shell.execute").reason,
            "UNKNOWN_SCOPE",
        )

    def test_invalid_manifest_denied(self):
        corrupted=copy.deepcopy(POWER)
        corrupted["entry"]["route_prefix"]="/api"
        d=self.decision(corrupted)
        self.assertFalse(d.allowed)
        self.assertEqual(d.reason,"INVALID_MANIFEST")


if __name__=="__main__":
    unittest.main()
