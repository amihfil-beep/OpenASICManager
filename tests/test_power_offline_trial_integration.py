"""Integration tests for private evidence chain with no Tuya POST."""
import hashlib
import hmac
from pathlib import Path
import tempfile
import unittest

from power_devices.dispatch_audit.repository import read_attempt_state
from power_devices.offline_trial_integration import prepare_offline_trial
from power_devices.sy1_telemetry import normalize_sy1_status
from power_devices.worker_approval import canonical_claims


class OfflineTrialIntegrationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        nonce_dir = base / "nonces"
        audit_dir = base / "audit"
        nonce_dir.mkdir(mode=0o700)
        audit_dir.mkdir(mode=0o700)
        self.nonce_path = str(nonce_dir / "approval-nonces.sqlite3")
        self.dispatch_path = str(
            audit_dir / "power-control-dispatch.sqlite3"
        )
        self.claims = {
            "action": "OFF",
            "actor": "asicadmin",
            "device": "1.1",
            "expires_at": 1050,
            "issued_at": 1000,
            "nonce": "c" * 32,
            "purpose": "openasicmanager-power-single-action-v1",
        }
        self.key = b"x" * 32
        self.signature = hmac.new(
            self.key,
            canonical_claims(**{
                field: self.claims[field]
                for field in ("actor", "device", "action", "nonce",
                              "issued_at", "expires_at")
            }),
            hashlib.sha256,
        ).hexdigest()
        self.telemetry = normalize_sy1_status([
            {"code": "switch", "value": True},
            {"code": "cur_current", "value": 41},
            {"code": "cur_voltage", "value": 2451},
            {"code": "cur_power", "value": 59},
            {"code": "fault", "value": 0},
        ])
        self.args = {
            "claims": self.claims,
            "signature_hex": self.signature,
            "verification_key": self.key,
            "actor": "asicadmin",
            "device": "1.1",
            "action": "OFF",
            "request_id": "e" * 32,
            "now": 1020,
            "observed_at": 1018,
            "telemetry": self.telemetry,
            "cloud_online": True,
            "miner_ip": "192.168.1.81",
            "miner_active_jobs": 0,
            "nonce_path": self.nonce_path,
            "dispatch_path": self.dispatch_path,
        }

    def run_trial(self, **changes):
        args = dict(self.args)
        args.update(changes)
        return prepare_offline_trial(**args)

    def test_complete_chain_records_prepared_but_never_sends(self):
        result = self.run_trial()
        self.assertEqual(result.decision, "BLOCKED")
        self.assertEqual(
            result.reason_codes, ("PHYSICAL_DISPATCH_DISABLED",)
        )
        self.assertTrue(result.nonce_consumed)
        self.assertTrue(result.intent_recorded)
        self.assertFalse(result.dispatchable)
        self.assertFalse(result.electrical_command_sent)
        self.assertEqual(
            read_attempt_state(
                request_id="e" * 32, path=self.dispatch_path,
            ), "NOT_SENT",
        )

    def test_replay_denied_no_duplicate_attempt(self):
        self.run_trial()
        second = self.run_trial()
        self.assertEqual(
            second.reason_codes, ("APPROVAL_PROOF_OR_REPLAY_REJECTED",)
        )
        self.assertFalse(second.intent_recorded)

    def test_active_job_never_consumes_nonce_or_creates_audit(self):
        result = self.run_trial(miner_active_jobs=1)
        self.assertIn(
            "ASIC_HAS_ACTIVE_CONTROL_JOBS", result.reason_codes,
        )
        self.assertFalse(result.nonce_consumed)
        self.assertFalse(Path(self.nonce_path).exists())
        self.assertFalse(Path(self.dispatch_path).exists())

    def test_stale_status_never_consumes_nonce(self):
        result = self.run_trial(observed_at=1005)
        self.assertIn(
            "CLOUD_STATUS_OBSERVATION_STALE", result.reason_codes,
        )
        self.assertFalse(Path(self.nonce_path).exists())

    def test_fault_never_consumes_nonce(self):
        faulted = normalize_sy1_status([
            {"code": "switch", "value": True},
            {"code": "cur_current", "value": 41},
            {"code": "cur_voltage", "value": 2451},
            {"code": "cur_power", "value": 59},
            {"code": "fault", "value": 2},
        ])
        result = self.run_trial(telemetry=faulted)
        self.assertIn(
            "DEVICE_REPORTS_ELECTRICAL_FAULT", result.reason_codes,
        )
        self.assertFalse(Path(self.nonce_path).exists())

    def test_tampered_signature_never_creates_audit(self):
        result = self.run_trial(signature_hex="0" * 64)
        self.assertEqual(
            result.reason_codes, ("APPROVAL_PROOF_OR_REPLAY_REJECTED",)
        )
        self.assertFalse(Path(self.dispatch_path).exists())

    def test_audit_error_consumes_nonce_but_cannot_send(self):
        result = self.run_trial(
            dispatch_path="/not/a/private/dir/power-control-dispatch.sqlite3"
        )
        self.assertEqual(
            result.reason_codes, ("DISPATCH_INTENT_AUDIT_FAILED",)
        )
        self.assertTrue(result.nonce_consumed)
        self.assertFalse(result.intent_recorded)
        self.assertFalse(result.electrical_command_sent)

    def test_other_circuit_blocked_before_nonce(self):
        result = self.run_trial(device="1.2")
        self.assertEqual(
            result.reason_codes, ("CIRCUIT_NOT_ACCEPTED_FOR_TRIAL",)
        )
        self.assertFalse(Path(self.nonce_path).exists())

    def test_no_network_sender_or_web_dependencies(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "app/power_devices/offline_trial_integration.py"
        ).read_text(encoding="utf-8")
        for forbidden in (
            "https_transport", "urlopen(", "send_once(",
            "requests.post(", "TuyaSingleCommandHTTPS",
            "worker_unix_deny", "@router",
        ):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
