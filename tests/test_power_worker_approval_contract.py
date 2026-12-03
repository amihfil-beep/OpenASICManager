"""Single-action approval proof contract; even valid signatures cannot switch."""
import hashlib
import hmac
import unittest

from power_devices.worker_approval import (
    canonical_claims, review_approval_proof,
)


KEY = b"unit-test-only-worker-approval-verification-key-2026"
CLAIMS = {
    "actor": "asicadmin",
    "device": "1.1",
    "action": "OFF",
    "nonce": "d" * 32,
    "issued_at": 1796210000,
    "expires_at": 1796210030,
    "purpose": "openasicmanager-power-single-action-v1",
}


def review(claims=None, *, key=KEY, signature=None,
           actor="asicadmin", device="1.1", action="OFF", now=1796210010):
    claims = dict(CLAIMS if claims is None else claims)
    if signature is None:
        signature = hmac.new(
            KEY,
            canonical_claims(**{
                field: claims[field] for field in (
                    "actor", "device", "action", "nonce",
                    "issued_at", "expires_at",
                )
            }),
            hashlib.sha256,
        ).hexdigest()
    return review_approval_proof(
        claims=claims, signature_hex=signature, verification_key=key,
        actor=actor, device=device, action=action, now=now,
    )


class WorkerApprovalContractTests(unittest.TestCase):
    def assert_cannot_switch(self, result):
        self.assertEqual(result.decision, "NOT_AUTHORIZED")
        self.assertFalse(result.dispatchable)
        self.assertFalse(result.electrical_command_sent)

    def test_valid_crypto_still_never_grants_permission(self):
        result = review()
        self.assertTrue(result.signature_valid)
        self.assertTrue(result.scoped)
        self.assertTrue(result.fresh)
        self.assert_cannot_switch(result)

    def test_wrong_signing_key_does_not_verify(self):
        result = review(key=b"x" * 32)
        self.assertFalse(result.signature_valid)
        self.assert_cannot_switch(result)

    def test_wrong_actor_device_or_action_not_scoped(self):
        for changes in (
            {"actor": "other"},
            {"device": "1.2"},
            {"action": "ON"},
        ):
            with self.subTest(changes=changes):
                result = review(**changes)
                self.assertTrue(result.signature_valid)
                self.assertFalse(result.scoped)
                self.assert_cannot_switch(result)

    def test_expired_future_and_overlong_proofs_denied(self):
        for now in (1796210000 - 1, 1796210030, 1796211000):
            with self.subTest(now=now):
                result = review(now=now)
                self.assertFalse(result.fresh)
                self.assert_cannot_switch(result)
        long_claims = dict(CLAIMS, expires_at=1796210100)
        self.assertFalse(review(long_claims).fresh)

    def test_claim_mutation_does_not_verify_original_signature(self):
        good_signature = hmac.new(
            KEY,
            canonical_claims(**{
                field: CLAIMS[field] for field in (
                    "actor", "device", "action", "nonce",
                    "issued_at", "expires_at",
                )
            }), hashlib.sha256,
        ).hexdigest()
        modified = dict(CLAIMS, device="1.2")
        result = review(modified, signature=good_signature)
        self.assertFalse(result.signature_valid)
        self.assert_cannot_switch(result)

    def test_extra_authorization_flag_is_rejected(self):
        result = review(dict(CLAIMS, authorized=True))
        self.assertFalse(result.signature_valid)
        self.assert_cannot_switch(result)


if __name__ == "__main__":
    unittest.main()
