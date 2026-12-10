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

## M4b server-side dry-run addition

- `module_sdk/power_service.py` authenticates a pinned Core UID with `SO_PEERCRED`, validates the request and returns `BLOCKED` for newly accepted operations. It contains **no** Tuya SDK, network sender, device client or live dispatch callback.
- `module_sdk/power_storage/repository.py` reserves each UUID under `BEGIN IMMEDIATE` in SQLite with synchronous full writes. Repeated UUID with the same payload never starts a second command; differing payload is rejected.
- After a service crash, an unfinalized `PENDING` operation remains `UNKNOWN`. It must be reconciled manually, not retried. This journal is an IPC safety foundation, not a substitute for the legacy worker's physical-outcome journal.
- `tests/test_power_service_m4b.py` covers restart recovery, duplicate and modified messages, concurrent reservation, UID rejection, and disabled hardware behavior.

**Deployment safety:** This is a library handler, not a runnable systemd service. Socket creation, pinned UID lookup, signing, packaging, versioned execution, activation, shutdown/drain, and hardware integration are intentionally absent. Do not register this as a ready Power service or enable module dispatch.

## Non-root dry-run daemon prototype

The opt-in `python -m module_sdk.power_daemon` prototype serves a single request at a time, verifies the calling Core UID and **always returns BLOCKED** for new commands. It uses no Tuya API and cannot operate actuators.

The runtime directory for the demo socket must be provisioned by a privileged operator, owned by the dedicated module user with its group set to the Core service's primary group, mode `02710` (setgid). The socket inherits this group and has mode `0660`. Access to the directory remains restricted to its owner/group. The journal path must be writable by the dedicated module account, not by Core. The daemon refuses to run as root and refuses an unsafe or existing socket. It does not create users, write systemd units, update paths, perform package installation or change any application setting.

**This remains a prototype**, NOT a signed executable deployment or an approved operational power module. Provisioning it on production would create an unsafe impression of readiness; defer deployment until signed-version installation, independent core authorization, audited service unit, lifecycle gating and dry-run staging verification are complete.
