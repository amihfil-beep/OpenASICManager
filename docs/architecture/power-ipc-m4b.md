# M4b — Power Control IPC (foundation)

This change adds a **dormant** Unix-socket client in `module_sdk/power_ipc.py`. It is not connected to the HTTP handlers, Tuya Worker, or electrical hardware. Existing legacy behavior remains unchanged.

## Boundary

- Endpoint: `/run/openasicmanager-modules/power/control.sock`, Unix stream socket.
- The Core client verifies `SO_PEERCRED` UID of the dedicated `oam-power` service before sending a command.
- Bounded UTF-8 JSON Lines v1 protocol; one request, one response. Required request fields: `version`, `request_id` (UUID), `device`, `action`, `actor`.
- Allowed device labels are 1.1–1.30 and commands ON/OFF. Only `asicadmin` is accepted by the client.
- A response must include matching `request_id`, protocol version, and one of `REPORTED_TARGET`, `ALREADY_SET`, `BLOCKED`, `UNKNOWN`.
- Timeout, socket loss, wrong UID, bad framing or bad correlation are **ambiguous outcomes**, not permission to resend.
- No automatic retry, no fallthrough to a legacy sender.

## Production prerequisites (not yet done)

1. Verify signed ZIP against executable payload, install to immutable versioned directories, use fixed service UID, harden systemd and socket directory permissions.
2. Implement the independent Power service and **server-side** peer authorization, durable idempotency journal, Tuya integration, and `UNKNOWN` recovery. Client-side checks alone do not authorize any physical operation.
3. Enforce module grants, active runtime state, user identity and approval at the Core gateway. Make disable/recovery stop new requests and drain in-flight commands.
4. Implement package rollback, crash recovery and integration tests using mocks (no physical switching).
5. Cut over explicitly on staging only; production stays on 0.11.2 until full acceptance.

**Do not enable POWER_MODULE_DISPATCH_APPROVED or deploy the experimental module to production.**
