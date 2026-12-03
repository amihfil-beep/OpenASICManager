"""Unix stream framing regression: fragmentation and oversized input."""
import json
import os
import socket
import threading
import time
import unittest

from power_devices.worker_unix_deny import deny_request


VALID = json.dumps({
    "device": "1.1",
    "action": "OFF",
    "confirmation": "ОТКЛЮЧИТЬ ПИТАНИЕ 1.1",
}, ensure_ascii=False).encode("utf-8") + b"\n"


class WorkerStreamFramingTests(unittest.TestCase):
    def exchange(self, parts):
        client, server = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        results = []
        errors = []

        def receiver():
            try:
                results.append(json.loads(deny_request(
                    server, expected_uid=os.getuid(),
                )))
            except BaseException as exc:
                errors.append(repr(exc))
            finally:
                server.close()

        thread = threading.Thread(target=receiver, daemon=True)
        thread.start()
        try:
            for part in parts:
                client.sendall(part)
                time.sleep(0.002)
            client.shutdown(socket.SHUT_WR)
            thread.join(timeout=3)
            self.assertFalse(thread.is_alive(), "Worker did not finish")
            self.assertEqual(errors, [])
            self.assertEqual(len(results), 1)
            return results[0]
        finally:
            client.close()

    def test_fragmented_valid_message_is_parsed_then_refused_by_policy(self):
        chunks = [VALID[:5], VALID[5:21], VALID[21:-1], VALID[-1:]]
        answer = self.exchange(chunks)
        self.assertEqual(answer["decision"], "BLOCKED")
        self.assertEqual(
            answer["reason_codes"][0],
            "HUMAN_ADMIN_AUTHORIZATION_NOT_VERIFIED",
        )
        self.assertFalse(answer["electrical_command_sent"])

    def test_extra_frame_and_trailing_bytes_are_rejected(self):
        for malformed in (VALID + b"x", VALID + VALID, b"{}\n{}\n"):
            with self.subTest(malformed=malformed[:20]):
                answer = self.exchange([malformed])
                self.assertEqual(
                    answer["reason_codes"][0], "INVALID_IPC_MESSAGE",
                )

    def test_oversized_and_unterminated_frames_are_rejected(self):
        for payload in (b"x" * 2049, VALID[:-1]):
            with self.subTest(length=len(payload)):
                answer = self.exchange([payload])
                self.assertEqual(
                    answer["reason_codes"][0], "INVALID_IPC_MESSAGE",
                )


if __name__ == "__main__":
    unittest.main()
