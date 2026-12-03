"""Release-candidate guardrails: Power Control remains deliberately non-operational.

These tests protect the integration between the already implemented web UI,
denial-only API, IPC worker, and separately implemented Tuya POST adapter.
Passing them does NOT authorize real electrical operation.
"""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from starlette.datastructures import Headers
from api.power_devices import create_power_devices_router
from power_devices.command_transport import PowerTransportError
from power_devices.https_transport import TuyaSingleCommandHTTPS
from power_devices.worker_policy import review_worker_proposal
from power_devices.worker_denial_journal import (
    WorkerJournalError, append_denial_event,
)


BASE = Path(__file__).resolve().parents[1]
PROPOSAL = {
    "device": "1.1",
    "action": "OFF",
    "confirmation": "ОТКЛЮЧИТЬ ПИТАНИЕ 1.1",
}


class MockBrowserRequest:
    def __init__(self):
        self.headers = Headers({
            "content-type": "application/json",
            "host": "asc.alvaruscapital.com",
            "origin": "https://asc.alvaruscapital.com",
            "x-remote-user": "asicadmin",
        })
        self.client = type("Peer", (), {"host": "127.0.0.1"})()

    async def body(self):
        return json.dumps(PROPOSAL, ensure_ascii=False).encode("utf-8")


class PowerReleaseCandidateAcceptance(unittest.TestCase):
    def test_api_always_blocks_even_if_probe_returns_denied(self):
        router = create_power_devices_router()
        endpoint = next(
            item.endpoint for item in router.routes
            if item.path == "/api/power/control/preview"
        )
        with patch("api.power_devices.app_config.POWER_DEVICES_ENABLED", True), \
             patch("api.power_devices.app_config.PUBLIC_DOMAIN",
                   "asc.alvaruscapital.com"), \
             patch("api.power_devices.app_config.POWER_WORKER_DENY_PROBE_ENABLED",
                   True), \
             patch("api.power_devices.power_worker_deny_probe",
                   return_value="WORKER_DENIED"):
            response = asyncio.run(endpoint(MockBrowserRequest()))
        body = json.loads(response.body)
        self.assertEqual(response.status_code, 423)
        self.assertEqual(body["decision"], "BLOCKED")
        self.assertFalse(body["electrical_command_sent"])
        self.assertFalse(body["control_enabled"])
        self.assertEqual(body["worker_status"], "WORKER_DENIED")

    def test_kernel_peer_uid_is_not_human_authorization(self):
        candidate = review_worker_proposal(
            PROPOSAL, peer_uid=999, expected_uid=999
        )
        self.assertEqual(candidate.decision, "BLOCKED")
        self.assertFalse(candidate.authorized)
        self.assertFalse(candidate.dispatchable)
        self.assertFalse(candidate.electrical_command_sent)
        self.assertIn(
            "HUMAN_ADMIN_AUTHORIZATION_NOT_VERIFIED",
            candidate.reason_codes,
        )

    def test_tuya_transport_never_enables_by_default(self):
        with self.assertRaises(PowerTransportError):
            TuyaSingleCommandHTTPS(region="central-europe")
        # No web application or IPC worker imports the HTTPS sender.
        for source in (
            "app/app.py",
            "app/api/power_devices.py",
            "app/power_devices/worker_unix_deny.py",
            "app/power_devices/worker_policy.py",
            "app/power_devices/ipc_client.py",
        ):
            with self.subTest(source=source):
                data = (BASE / source).read_text(encoding="utf-8")
                self.assertNotIn("https_transport", data)

    def test_missing_durable_denial_journal_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            bad_path = str(Path(temporary) / "missing" / "denials.jsonl")
            with self.assertRaises(WorkerJournalError):
                append_denial_event(
                    peer_uid=999,
                    reason="HUMAN_ADMIN_AUTHORIZATION_NOT_VERIFIED",
                    path=bad_path,
                )

    def test_release_contains_no_worker_auto_install(self):
        unit = (
            BASE / "deploy/systemd/openasicmanager-power-deny.service"
        ).read_text(encoding="utf-8")
        self.assertNotIn("[Install]", unit)
        self.assertIn("PrivateNetwork=true", unit)
        self.assertIn("RestrictAddressFamilies=AF_UNIX", unit)
        self.assertIn("User=openasicmanager-power", unit)

    def test_preview_remains_bounded_to_single_device(self):
        for candidate in (
            {**PROPOSAL, "device": "1.1,1.2"},
            {**PROPOSAL, "device_id": "untrusted"},
            {**PROPOSAL, "administrator_verified": True},
        ):
            with self.subTest(candidate=candidate):
                result = review_worker_proposal(
                    candidate, peer_uid=999, expected_uid=999
                )
                self.assertEqual(result.decision, "BLOCKED")
                self.assertFalse(result.dispatchable)


if __name__ == "__main__":
    unittest.main()
