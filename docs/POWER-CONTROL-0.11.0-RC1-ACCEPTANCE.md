# OpenASICManager 0.11.0 Power Control — RC1 acceptance record

Status: **DRAFT / NO LIVE ELECTRICAL OPERATIONS**  
Source: stacked pull requests #141–#151, consolidated into one candidate from `main`.

## What has been integrated

- Existing `/power` cards include ON/OFF *preview* controls. Only circuit 1.1 permits opening the confirmation dialog in appropriate cached conditions; all other physical controls remain disabled.
- `POST /api/power/control/preview` validates one device + ON/OFF + exact Russian confirmation, returning **HTTP 423 BLOCKED**.
- Nginx Basic Auth forwards `X-Remote-User $remote_user` to a web process listening on loopback. A direct local HTTP request can spoof `X-Remote-User`. That value is **NOT** sufficient for power authorization.
- Optional diagnostic `POWER_WORKER_DENY_PROBE_ENABLED=false` can send a refusal-only IPC request over a Unix socket to a separately isolated, unprivileged worker.
- Unix worker validates `SO_PEERCRED` UID and its own exact single-switch intent policy. **Both valid and invalid requests are denied**.
- Worker denial JSONL is private and fsynced before a normal reply. This journal records **denials only**, and is **not tamper-proof**, cannot prove real commands, and is not the eventual durable dispatch audit.
- Offline simulation records review and synthetic events. `REVIEW_ONLY` is never permission to switch.
- RC1 now contains a **separate private durable dispatch-intent ledger** (`dispatch_audit/repository.py`) that can only record `PREPARED`; its immutable `dispatch_enabled=0` guard prohibits SEND_STARTED and RESULT_REPORTED. It does NOT document actual Tuya attempts.
- RC1 also includes a **worker-side signed approval proof verifier contract**, whose valid cryptographic signature, scope and freshness intentionally still return `NOT_AUTHORIZED`. No independent human signer or live integration exists.
- **Worker-owned second factor implemented:** a separate six-digit TOTP for operator `asicadmin`, stored under `/etc/openasicmanager-power/operators.json` and never exposed to the web process. Codes are one-time and their use is atomically consumed in private SQLite; at most five guesses per operator in five minutes. A valid code still returns **423 BLOCKED**, with `PHYSICAL_LINE_NOT_VERIFIED` logged to the worker denial journal alongside the verified operator (never the code).
- Web form `POST /api/power/control/verify-operator` is separate from preview and **disabled by default** via `POWER_WORKER_TOTP_PREVIEW_ENABLED=false`. The current Basic Auth name is an untrusted consistency hint; the independent TOTP secret is required for verification.
- `scripts/power-worker-enroll-asicadmin.py` creates a random operator TOTP credential only on an interactive root terminal, after provisioning the dedicated account; it never enables a service or power switching.
- An independent single-command Tuya HTTPS sender exists in source code, but **nothing in the runtime calls it**. It is not a full executor.

## Source and CI acceptance

- Candidate branches ahead of `main`, changes originally assembled in PR #141–#151.
- All parent PR tips completed their required CI runs before this consolidated RC was drafted.
- Release-specific tests: `tests/test_power_release_0110_acceptance.py`.
- Verify **both new candidate CI workflows** and review the full diff against current `main`.
- Existing running 0.10.1 deployment and real devices are not modified by preparing this branch.

## Release blockers (required before any live ON/OFF)

1. **Production authorization and provisioning** — worker TOTP verification and replay protection exist, but enrollment and deployed trust boundaries must be verified, protection against admin account compromise must be reviewed, and an independently issued **operation-scoped approval** must be integrated and consumed before live dispatch. Neither TOTP alone nor `X-Remote-User` nor a signed proof grants electrical authority.
2. **Hardware mapping** — validate the actual Tuya device ID and Boolean switch DP for circuit 1.1 against the physical panel, with supervised on-site recovery and evidence of the powered ASIC load.
3. **Live fresh readback** — independently query Tuya immediately before acting, not the two-hour read-only cache. Confirm unique DP and device connectivity.
4. **Protect active jobs and downstream loads** — verify the maintenance window, ASIC job quiescence and impact on other loads.
5. **Actual dispatch ledger** — the new private intent ledger handles PREPARED and replay denial, but actual SEND_STARTED / RESULT_REPORTED remain hard-disabled. Add a separately reviewed crash-safe execution transaction and recovery procedure; an interrupted POST must be UNKNOWN and must never be automatically retried.
6. **Hard kill switch and rollout procedure** — default OFF, explicit operator-controlled enablement, recovery instructions, zero bulk operations, test circuit 1.1 first.
7. **Integration and security review** — source review, actual Nginx/systemd/socket permissions, live-worker restart, fault injection, monitoring, rollback and independent operator signoff.

## Operator acceptance checklist for current RC1 (NO POWER SWITCHING)

- [ ] Consolidated PR CI green; inspect full diff and path permissions
- [ ] Confirm `/power` still renders existing 0.10.1 read-only information
- [ ] Confirm POST preview returns 423 with `electrical_command_sent=false`
- [ ] Confirm invalid actor, missing Origin and bulk device inputs do not reach worker
- [ ] Confirm worker socket unavailable returns blocked/no command
- [ ] Confirm Unix STREAM JSON fragmented across multiple recv calls is assembled within 2048 bytes and 3-second deadline; extra/truncated/malformed frames remain BLOCKED
- [ ] Confirm worker valid UID returns blocked/no command, refusal event persisted
- [ ] Confirm journal unwritable closes connection without claiming a completed command
- [ ] Confirm pre-attempt dispatch ledger refuses SEND_STARTED, RESULT_REPORTED and replay
- [ ] Confirm valid/expired/forged signed approval proof NEVER grants dispatch
- [ ] Confirm TOTP replay, bad-code rate limiting, spoofed actor, and verified-operator journal entries, with no OTP in logs
- [ ] Confirm verify-operator endpoint always returns HTTP 423 and is default-off
- [ ] Confirm no Tuya Cloud POST is emitted during any acceptance test
- [ ] Confirm no unit auto-install or service auto-start
- [ ] Approve explicit future physical 1.1 trial separately

## Deployment decision

**NOT APPROVED FOR PHYSICAL CONTROL.** Do not merge this RC to `main`, install a new worker on the current machine or enable dispatch without an additional release/security review and explicit go/no-go for physical circuit 1.1. Any future production deployment must preserve existing mining operations and allow safe rollback.
