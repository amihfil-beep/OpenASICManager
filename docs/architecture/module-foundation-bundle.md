# OpenASICManager 0.12.0 — Module Foundation bundle (M1b + package preflight)

**Status:** development-only candidate; not yet released or deployed.  
**Production baseline:** 0.11.2, ASIC/Telegram and working Tuya Power remain unchanged.

## Product boundaries — no exceptions

OpenASICManager Core always contains:
1. ASIC inventory, polling, monitoring and telemetry.
2. ASIC command queues, schedules, maintenance and operations.
3. Telegram notification and alert delivery.
4. Authentication, audit, backup, health and update/rollback.
5. The module manager framework.

Optional extensions handle vendor-specific network APIs:
Tuya circuit breakers, cameras, valves/actuators and other equipment.
The Core never requires a module to boot and does not import third-party code.

## Delivered in this bundle

### Lifecycle: describe, update, remove

Admin interface `/modules` and API:
- `GET /api/modules` — list sanitized metadata and capabilities.
- `GET /api/modules/metadata/{slug}` — read a manifest for an already-disabled module.
- `POST /api/modules/metadata` — register a **validated JSON manifest**.
- `PUT /api/modules/metadata/{slug}` — update the same ID/slug to a strictly
  higher semantic version.
- `DELETE /api/modules/metadata/{slug}` — remove the disabled metadata entry.

These are deliberately **metadata actions**, not package installation.
No executable files are copied, no Unix services or schedulers are started,
no permissions are granted, and no new module API routes become active.
The button **Enable** is shown as unavailable rather than misrepresenting
unimplemented execution as enabled.

For HTTP writes: Nginx-asserted administrator `asicadmin`, loopback upstream
peer, exact Host and HTTPS Origin are required. JSON bodies are capped at
16 KiB, manifest validation checks every field, and updates are transactional.
Nginx must be configured to overwrite incoming identity headers and never
expose the upstream directly. The eventual isolated executor needs its own
end-to-end authorization, not only HTTP Origin checks.

### Vendor package preflight — untrusted until signed

`module_sdk.package.inspect_package()` inspects ZIP archives offline and
returns a normalized package digest, module ID, version, member count and
security status. It never extracts, imports or executes code.

Rejected:
- Missing `module.json`, malformed manifests, forbidden permissions.
- Absolute paths, `../` traversal, backslashes, duplicate members.
- Symbolic links, hardlink/special-file metadata and confusing directory types.
- Oversized archives, excessively compressed entries, too many files.
- Non-ZIP data and symbolic links to the ZIP itself.

Example local CLI **only after M1 developer checkout, never production before
release**:
```bash
sudo python3 scripts/openasicmanager-modules inspect /tmp/module.zip
```

The `TRUST: UNVERIFIED; EXECUTION: DISABLED` status is **required**, even if
an archive contains a file claiming to be a signature. A SHA-256 digest
identifies the package; it does not prove a trusted publisher.

### Navigation and module status

Core has a permanent `Модули` link, visible even with an empty registry.
The registry continues to enumerate modules as `INSTALLED_DISABLED`, with
no enabled module navigation. Any error with module registry initialization
is isolated from the normal ASIC + Telegram Core startup.

### Operations preserved

- `/power`, existing Tuya worker/socket, signed HTTPS switch command and
  durable UNKNOWN journal are **not changed** in this bundle.
- Circuit `1.15` remains a known missing/offline issue, not a module error.
- No physical relay changes are performed by package inspection or
  module metadata registration.
- The Core's normal update/rollback and database backup remain in place.

## Security and integration roadmap

| Next milestone | Implementation | Prerequisite for production |
| --- | --- | --- |
| M2a | Signed module packages and trusted publisher keys | Signature verification against admin-approved trust anchors |
| M2b | Isolated module identity and scoped Core API | Unix peer, identity propagation, deny-by-default permission tests |
| M3 | Systemd service lifecycle, staged install, rollback | Crash recovery, least privilege and health-based activation |
| M4 | Convert existing Tuya Power into official module | Regression against 0.11.2 live behavior; no unsolicited switches |
| M5 | SDK sample modules for cameras/valves | No Core source changes needed to integrate compliant extensions |
| M6 | Full acceptance and 0.12.0 release | Core/Telegram/ASIC and Tuya regression, rollback |

Do not allow unsigned ZIP packages to enable services simply because their
manifest validated; the manager does not yet support production-grade
service activation.

## Quality gates

- `tests/test_module_registry_m1.py`: compatibility and Core isolation.
- `tests/test_module_platform_bundle.py`: browser create/update/delete,
  authorization, CSRF, immutability and enabled=False.
- `tests/test_module_package_inspection.py`: package static safety.
- `tests/test_module_sdk_manifest_v1.py`: strict API v1 schema.
- GitHub CI smoke tests and complete Core unit-test suite.

**This branch is not a production release.** VERSION stays at 0.11.2 until
the full 0.12.0 feature set is ready and validated.
