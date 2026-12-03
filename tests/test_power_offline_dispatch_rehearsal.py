"""End-to-end offline rehearsal tests. No real Tuya HTTP is reachable."""
import hashlib
import hmac
from pathlib import Path
import tempfile
import unittest

from power_devices.command_transport import (
    InjectedTuyaCommandTransport, prepare_single_switch_post,
)
from power_devices.execution_lock.repository import inspect_circuit_lock
from power_devices.offline_dispatch_rehearsal import rehearse_single_power_attempt
from power_devices.sy1_telemetry import normalize_sy1_status
from power_devices.worker_approval import canonical_claims


def sy1(on=True, fault=0):
    return normalize_sy1_status([
        {"code": "switch", "value": on},
        {"code": "cur_current", "value": 41},
        {"code": "cur_voltage", "value": 2451},
        {"code": "cur_power", "value": 59},
        {"code": "fault", "value": fault},
    ])


class OfflineDispatchRehearsalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        for folder in ("n", "d", "l"):
            (base / folder).mkdir(mode=0o700)
        self.nonce_path = str(base / "n" / "approval-nonces.sqlite3")
        self.dispatch_path = str(base / "d" / "power-control-dispatch.sqlite3")
        self.lock_path = str(base / "l" / "power-operation-locks.sqlite3")
        self.key = b"x" * 32
        self.claims = dict(
            actor="asicadmin", device="1.1", action="OFF",
            nonce="c" * 32, issued_at=1000, expires_at=1050,
            purpose="openasicmanager-power-single-action-v1",
        )
        self.signature = hmac.new(
            self.key, canonical_claims(**{
                field: self.claims[field]
                for field in ("actor", "device", "action", "nonce",
                              "issued_at", "expires_at")
            }), hashlib.sha256,
        ).hexdigest()
        self.prepared = prepare_single_switch_post(
            access_id="test_client", access_secret="test_secret",
            access_token="test_token", device_id="abcdef123456",
            desired_on=False, timestamp_ms="1796210010000",
            nonce="abcdef1234567890",
        )
        self.calls = []
        self.reads = []

    def fake_transport(self, response=b'{"success":true,"result":true}'):
        def invoke(path, headers, body):
            self.calls.append(body)
            if isinstance(response, BaseException):
                raise response
            return response
        return InjectedTuyaCommandTransport(
            request_callable=invoke, test_mode=True,
        )

    def readback(self, on=False):
        self.reads.append(1)
        return [{"code": "switch", "value": on}]

    def run_rehearsal(self, response=b'{"success":true,"result":true}',
                      **changes):
        args = dict(
            claims=self.claims, signature_hex=self.signature,
            verification_key=self.key, actor="asicadmin",
            device="1.1", action="OFF", request_id="e" * 32,
            now=1020, observed_at=1018, telemetry=sy1(),
            cloud_online=True, miner_ip="192.168.1.81",
            miner_active_jobs=0,
            nonce_path=self.nonce_path, dispatch_path=self.dispatch_path,
            lock_path=self.lock_path, prepared=self.prepared,
            transport=self.fake_transport(response),
            synthetic_readback=self.readback,
        )
        args.update(changes)
        return rehearse_single_power_attempt(**args)

    def test_ack_and_matching_readback_still_lock_for_reconciliation(self):
        result = self.run_rehearsal()
        self.assertEqual(result.state, "REPORTED_TARGET")
        self.assertEqual(result.synthetic_attempts, 1)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self.reads), 1)
        self.assertFalse(result.electrical_command_sent)
        self.assertFalse(result.dispatchable)
        state = inspect_circuit_lock(label="1.1", path=self.lock_path)
        self.assertEqual(state["state"], "AWAITING_RECONCILIATION")
        self.assertTrue(state["locked"])

    def test_timeout_unknown_never_retries(self):
        result = self.run_rehearsal(response=TimeoutError("timeout"))
        self.assertEqual(result.state, "UNKNOWN")
        self.assertEqual(result.synthetic_attempts, 1)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.reads, [])
        self.assertTrue(
            inspect_circuit_lock(label="1.1", path=self.lock_path)["locked"]
        )

    def test_rejected_post_does_not_readback(self):
        result = self.run_rehearsal(response=b'{"success":false}')
        self.assertEqual(result.state, "REJECTED")
        self.assertEqual(self.reads, [])
        self.assertEqual(len(self.calls), 1)

    def test_unexpected_ack_becomes_unknown(self):
        result = self.run_rehearsal(response=b'{"success":true}')
        self.assertEqual(result.state, "UNKNOWN")
        self.assertEqual(len(self.calls), 1)

    def test_mismatching_readback_never_claims_target(self):
        result = self.run_rehearsal(synthetic_readback=lambda: self.readback(True))
        self.assertEqual(result.state, "REPORTED_MISMATCH")
        self.assertTrue(result.circuit_locked)

    def test_unavailable_readback_is_unknown(self):
        def broken():
            raise OSError("fake read failure")
        result = self.run_rehearsal(synthetic_readback=broken)
        self.assertEqual(result.state, "UNKNOWN")
        self.assertEqual(len(self.calls), 1)

    def test_stale_evidence_no_synthetic_send(self):
        result = self.run_rehearsal(observed_at=995)
        self.assertEqual(result.state, "BLOCKED")
        self.assertEqual(self.calls, [])

    def test_bad_signature_no_synthetic_send(self):
        result = self.run_rehearsal(signature_hex="0" * 64)
        self.assertEqual(result.state, "BLOCKED")
        self.assertEqual(self.calls, [])

    def test_replay_never_sends_twice(self):
        self.run_rehearsal()
        again = self.run_rehearsal()
        self.assertEqual(again.state, "BLOCKED")
        self.assertEqual(len(self.calls), 1)

    def test_active_asic_job_never_sends(self):
        result = self.run_rehearsal(miner_active_jobs=2)
        self.assertEqual(result.state, "BLOCKED")
        self.assertEqual(self.calls, [])

    def test_wrong_action_body_denied_before_approval(self):
        changed = dict(self.prepared)
        changed["body"] = b'{"commands":[{"code":"switch","value":true}]}'
        with self.assertRaises(ValueError):
            self.run_rehearsal(prepared=changed)
        self.assertEqual(self.calls, [])
        self.assertFalse(Path(self.nonce_path).exists())

    def test_mock_adapter_required_even_for_rehearsal(self):
        class FakeProductionAdapter:
            def send_once(self, prepared):
                raise AssertionError("MUST NEVER EXECUTE")
        with self.assertRaises(ValueError):
            self.run_rehearsal(transport=FakeProductionAdapter())
        self.assertEqual(self.calls, [])

    def test_no_production_web_or_https_sender_import(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "app/power_devices/offline_dispatch_rehearsal.py"
        ).read_text(encoding="utf-8")
        for forbidden in (
            "from power_devices.https_transport import",
            "from power_devices.tuya_cloud import",
            "urlopen(", "requests.post(", "TuyaSingleCommandHTTPS(",
        ):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
