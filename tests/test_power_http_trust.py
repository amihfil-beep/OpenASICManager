"""Fail-closed review of purported administrator and browser origin."""
import unittest
from power_devices.http_trust import review_power_http_boundary


VALID = dict(
    peer_ip="127.0.0.1",
    host="asc.alvaruscapital.com",
    origin="https://asc.alvaruscapital.com",
    content_type="application/json",
    claimed_username="asicadmin",
    public_domain="asc.alvaruscapital.com",
)


class PowerHTTPTrustTests(unittest.TestCase):
    def review(self, **overrides):
        args = {**VALID, **overrides}
        return review_power_http_boundary(**args)

    def test_even_perfect_request_must_never_authorize(self):
        for verified in (False, True):
            with self.subTest(verified=verified):
                result = self.review(proxy_boundary_verified=verified)
                self.assertEqual(result.decision, "BLOCKED")
                self.assertFalse(result.authorized)
                self.assertFalse(result.electrical_command_sent)
                self.assertIn("POWER_DISPATCH_DISABLED", result.reason_codes)
                self.assertEqual(result.claimed_actor, "WEB:asicadmin")

    def test_spoofed_identity_cannot_authorize(self):
        for value in ("root", "admin", "", "asicadmin,root", "ASICADMIN"):
            with self.subTest(value=value):
                result = self.review(claimed_username=value)
                self.assertFalse(result.authorized)
                self.assertIn("ADMIN_IDENTITY_NOT_VERIFIED", result.reason_codes)

    def test_direct_remote_client_denied(self):
        result = self.review(peer_ip="203.0.113.8")
        self.assertIn("UNTRUSTED_REQUEST_PEER", result.reason_codes)

    def test_origin_guard_rejects_cross_origin_and_insecure_variants(self):
        for origin in (
            "", "http://asc.alvaruscapital.com",
            "https://evil.example", "https://asc.alvaruscapital.com.evil.example",
            "https://asc.alvaruscapital.com:443",
            "https://asc.alvaruscapital.com/",
            "null",
        ):
            with self.subTest(origin=origin):
                result = self.review(origin=origin)
                self.assertIn("CROSS_ORIGIN_REQUEST_DENIED", result.reason_codes)

    def test_host_spoof_and_content_type_denied(self):
        self.assertIn(
            "UNTRUSTED_HOST",
            self.review(host="evil.example").reason_codes,
        )
        self.assertIn(
            "CONTENT_TYPE_REJECTED",
            self.review(content_type="text/plain").reason_codes,
        )

    def test_proxy_unverified_by_default(self):
        result = self.review()
        self.assertIn("NGINX_IDENTITY_BOUNDARY_UNVERIFIED", result.reason_codes)
        self.assertFalse(result.authorized)


if __name__ == "__main__":
    unittest.main()
