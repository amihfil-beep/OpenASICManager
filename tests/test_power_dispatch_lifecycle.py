"""Never retry uncertain Tuya commands; even reported target is not contact proof."""
import unittest

from power_devices.dispatch_lifecycle import (
    DispatchLifecycleError,
    describe_off_on_recovery,
    review_dispatch_events,
)


PREPARED = {"phase": "PREPARED", "outcome": None}
STARTED = {"phase": "SEND_STARTED", "outcome": None}


def completed(result):
    return [PREPARED, STARTED, {
        "phase": "RESULT_REPORTED",
        "outcome": result,
    }]


class PowerDispatchLifecycleTests(unittest.TestCase):
    def test_prepared_only_was_not_sent_but_cannot_retry_automatically(self):
        value = review_dispatch_events([PREPARED])
        self.assertEqual(value.state, "NOT_SENT")
        self.assertFalse(value.safe_to_retry)
        self.assertIs(value.electrical_command_sent, False)

    def test_interrupted_send_is_terminal_unknown(self):
        value = review_dispatch_events([PREPARED, STARTED])
        self.assertEqual(value.state, "UNKNOWN")
        self.assertIsNone(value.electrical_command_sent)
        self.assertFalse(value.safe_to_retry)

    def test_api_ack_and_readback_are_not_contact_proof(self):
        for result in (
            "REJECTED", "UNKNOWN", "REPORTED_TARGET", "REPORTED_MISMATCH"
        ):
            with self.subTest(result=result):
                value = review_dispatch_events(completed(result))
                self.assertEqual(value.state, result)
                self.assertFalse(value.safe_to_retry)
                self.assertFalse(value.relay_contact_verified)

    def test_out_of_order_events_never_guess_send_state(self):
        invalid = (
            [STARTED],
            [PREPARED, PREPARED],
            [PREPARED, {"phase": "RESULT_REPORTED",
                        "outcome": "REPORTED_TARGET"}],
            [PREPARED, STARTED, STARTED],
            [PREPARED, STARTED, {"phase": "RESULT_REPORTED",
                                "outcome": "ACKNOWLEDGED_NOT_VERIFIED"}],
            [PREPARED, STARTED, {"phase": "RESULT_REPORTED",
                                "outcome": None}],
        )
        for events in invalid:
            with self.subTest(events=events):
                with self.assertRaises(DispatchLifecycleError):
                    review_dispatch_events(events)

    def test_unknown_off_requires_operator_reconciliation(self):
        value = describe_off_on_recovery(
            off_events=[PREPARED, STARTED]
        )
        self.assertEqual(
            value["next_step"], "REQUIRE_OPERATOR_RECONCILIATION"
        )
        self.assertEqual(value["automatic_retries"], 0)

    def test_reported_off_needs_distinct_on_approval(self):
        value = describe_off_on_recovery(
            off_events=completed("REPORTED_TARGET")
        )
        self.assertEqual(
            value["next_step"], "REQUIRE_NEW_INDEPENDENT_ON_AUTHORIZATION"
        )

    def test_reported_on_still_needs_miner_recovery(self):
        value = describe_off_on_recovery(
            off_events=completed("REPORTED_TARGET"),
            on_events=completed("REPORTED_TARGET"),
        )
        self.assertEqual(
            value["next_step"], "VERIFY_MINER_RECOVERY_INDEPENDENTLY"
        )
        self.assertFalse(value["electrical_control_available"])

    def test_uncertain_on_never_reports_recovered(self):
        value = describe_off_on_recovery(
            off_events=completed("REPORTED_TARGET"),
            on_events=[PREPARED, STARTED],
        )
        self.assertEqual(
            value["next_step"], "REQUIRE_OPERATOR_RECONCILIATION"
        )

    def test_no_web_or_network_import_in_reducer(self):
        import inspect
        from power_devices import dispatch_lifecycle
        source = inspect.getsource(dispatch_lifecycle)
        self.assertNotIn("import socket", source)
        self.assertNotIn("import urllib", source)
        self.assertNotIn("TuyaSingleCommandHTTPS", source)


if __name__ == "__main__":
    unittest.main()
