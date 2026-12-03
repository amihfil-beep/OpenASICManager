"""Worker-side policy denies electrical commands independently of HTTP."""
import unittest

from power_devices.worker_policy import review_worker_proposal


def proposal(device="1.1", action="OFF"):
    word = "ВКЛЮЧИТЬ" if action == "ON" else "ОТКЛЮЧИТЬ"
    return {
        "device": device,
        "action": action,
        "confirmation": word + " ПИТАНИЕ " + device,
    }


class WorkerPolicyTests(unittest.TestCase):
    def review(self, candidate, uid=999, expected=999):
        return review_worker_proposal(
            candidate, peer_uid=uid, expected_uid=expected,
        )

    def assert_blocked(self, result):
        self.assertEqual(result.decision, "BLOCKED")
        self.assertFalse(result.authorized)
        self.assertFalse(result.dispatchable)
        self.assertFalse(result.electrical_command_sent)

    def test_correct_single_circuit_still_requires_independent_evidence(self):
        for label in ("1.1", "1.14", "1.30"):
            for action in ("ON", "OFF"):
                with self.subTest(label=label, action=action):
                    result = self.review(proposal(label, action))
                    self.assert_blocked(result)
                    self.assertIn(
                        "HUMAN_ADMIN_AUTHORIZATION_NOT_VERIFIED",
                        result.reason_codes,
                    )
                    self.assertIn(
                        "PHYSICAL_LINE_NOT_VERIFIED", result.reason_codes,
                    )
                    self.assertIn(
                        "DURABLE_EXECUTION_AUDIT_NOT_READY",
                        result.reason_codes,
                    )

    def test_uid_is_process_identity_not_human_authorization(self):
        self.assertEqual(
            self.review(proposal(), uid=1000).reason_codes,
            ("UNAUTHORIZED_PEER",),
        )
        self.assertEqual(
            self.review(proposal(), uid=999, expected=1000).reason_codes,
            ("UNAUTHORIZED_PEER",),
        )
        self.assert_blocked(self.review(proposal(), uid=999, expected=999))

    def test_browser_flags_and_device_ids_cannot_be_authorized(self):
        for field, value in (
            ("actor", "WEB:asicadmin"),
            ("administrator_verified", True),
            ("physical_mapping_verified", True),
            ("device_id", "abcdef123456"),
            ("enable_transport", True),
            ("request_key", "a" * 32),
        ):
            with self.subTest(field=field):
                payload = proposal()
                payload[field] = value
                result = self.review(payload)
                self.assert_blocked(result)
                self.assertEqual(result.reason_codes, ("INVALID_IPC_MESSAGE",))

    def test_rejects_malformed_target_confirmation_and_bulk(self):
        for candidate in (
            {},
            proposal("1.0"),
            proposal("1.31"),
            proposal("1.01"),
            proposal("1.1,1.2"),
            proposal("1.1/commands"),
            proposal("1.1", "PAUSE"),
            {"device": "1.1", "action": "ON",
             "confirmation": "ОТКЛЮЧИТЬ ПИТАНИЕ 1.1"},
            {"device": True, "action": "OFF",
             "confirmation": "ОТКЛЮЧИТЬ ПИТАНИЕ True"},
        ):
            with self.subTest(candidate=candidate):
                result = self.review(candidate)
                self.assert_blocked(result)
                self.assertEqual(result.reason_codes, ("INVALID_IPC_MESSAGE",))


if __name__ == "__main__":
    unittest.main()
