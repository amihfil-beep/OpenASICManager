"""HMAC-scoped approval cannot be replayed and never enables electricity."""
import hashlib
import hmac
from pathlib import Path
import tempfile
import unittest

from power_devices.worker_approval import canonical_claims
from power_devices.worker_approval_nonce import (
    NonceLedgerError, verify_and_consume_approval,
)


class VerifiedApprovalNonceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        directory = Path(temp.name) / "secrets"
        directory.mkdir(mode=0o700)
        self.path = str(directory / "approval-nonces.sqlite3")
        self.key = b"v" * 32
        self.claims = {
            "action": "OFF",
            "actor": "asicadmin",
            "device": "1.1",
            "expires_at": 1040,
            "issued_at": 1000,
            "nonce": "d" * 32,
            "purpose": "openasicmanager-power-single-action-v1",
        }
        self.signature = hmac.new(
            self.key,
            canonical_claims(**{
                field: self.claims[field] for field in (
                    "actor", "device", "action", "nonce",
                    "issued_at", "expires_at",
                )
            }),
            hashlib.sha256,
        ).hexdigest()

    def verify(self, **changes):
        args = {
            "claims": self.claims,
            "signature_hex": self.signature,
            "verification_key": self.key,
            "actor": "asicadmin",
            "device": "1.1",
            "action": "OFF",
            "now": 1010,
            "path": self.path,
        }
        args.update(changes)
        return verify_and_consume_approval(**args)

    def test_correct_signature_consumes_once_without_dispatch(self):
        result = self.verify()
        self.assertTrue(result["proof_verified"])
        self.assertTrue(result["nonce_consumed"])
        self.assertFalse(result["dispatchable"])
        self.assertFalse(result["power_authorized"])
        self.assertFalse(result["electrical_command_sent"])
        with self.assertRaises(NonceLedgerError):
            self.verify()

    def test_wrong_actor_device_action_rejected_before_consumption(self):
        for change in (
            {"actor": "anotheradmin"},
            {"device": "1.2"},
            {"action": "ON"},
            {"signature_hex": "0" * 64},
            {"now": 1050},
        ):
            with self.subTest(change=change):
                with self.assertRaises(NonceLedgerError):
                    self.verify(**change)
        self.assertFalse(Path(self.path).exists())
        self.verify()

    def test_mutated_claim_never_reuses_original_signature(self):
        tampered = dict(self.claims, nonce="e" * 32)
        with self.assertRaises(NonceLedgerError):
            self.verify(claims=tampered)
        self.assertFalse(Path(self.path).exists())


if __name__ == "__main__":
    unittest.main()
