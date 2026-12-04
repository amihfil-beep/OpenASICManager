# OpenASICManager Module SDK v1 — M0 contract

**Phase:** M0 specification + pure validator, **not an installer**.  
**Core baseline:** 0.11.2.  
**API contract version:** 1.0; manifest schema: 1.

## Product boundaries

**The always-installed OpenASICManager Core includes:**
- ASIC discovery, inventory, telemetry and monitoring
- ASIC pause/resume, job scheduling, control queues and health
- Telegram notifications, policies, delivery, and alerts
- User authentication and access control
- Audit events, operational history, backup and maintenance
- Core update, rollback and health checks
- Module manager and Module API (implemented in a later milestone)

**Modules are optional additions**, not replacements for any Core capability.
Examples: smart breakers (Tuya), CCTV cameras (ONVIF or vendor API), valves
(industrial controller API), additional automation systems, new reporting
dashboards and integrations. Each vendor-specific driver stays inside its
module, not inside Core. A module can call documented Core API methods only
with explicit scoped permissions.

A module may be absent, disabled, unhealthy, or incompatible while
ASIC control, Telegram notifications and monitoring continue normally.
The Core cannot require any module to boot.

## Trust classes

1. Official OpenASICManager modules use exactly the same manifest and
   permission contract as future third-party modules.
2. Third-party code is never imported as a Python dependency of Core. It runs
   as a dedicated service/process with its own Unix account, storage and
   capability grants. Modules can be written in different languages if they
   satisfy the HTTP/Unix-socket protocol.
3. Manifest validation is not authorization. M0 code can **inspect** a manifest
   only. It cannot grant permissions, create processes, install a package,
   register routes, or send device commands.

Package signatures, admin consent and rollback belong to M2/M3 and must be
implemented before enabling third-party package installation.

## Manifest v1

The canonical format is strict UTF-8 **JSON** (not YAML). JSON avoids runtime
YAML-parser dependencies and ambiguous input. Examples:
- `docs/architecture/examples/power.module.json`
- `docs/architecture/examples/cameras.module.json`

Required root fields: `schema`, `id`, `slug`, `name`, `version`,
`vendor`, `core_api`, `kind`, `entry`, `navigation`, `permissions`,
`health`. Unknown fields are rejected, including secrets/credentials.

- `schema`: integer exactly `1`
- `id`: permanent lower-case DNS-style developer namespace, such as
  `org.openasicmanager.power` or `com.example.cameras`
- `slug`: lower-case, URL-safe routing name, unique and immutable for a
  module installation; no reserved Core path names
- `version`: semantic `MAJOR.MINOR.PATCH` with no leading zeroes
- `core_api`: currently exact `>=1.0,<2.0`
- `kind`: exact `isolated-service`
- `entry.route_prefix`: exact `/modules/{slug}`
- `entry.upstream`: exact
  `unix:/run/openasicmanager-modules/{slug}/http.sock`
- `navigation`: 1–8 entries, each with a human title, icon and
  path nested under its own module route
- `permissions`: subset of the v1 defined scopes, no duplicates
- `health.path`: exact `/internal/health`

Names and icon labels are **data**, not injected HTML; Core must escape them
when rendering. A module may not register arbitrary root URLs, shadow the
Core navigation or supply external upstreams. All module URLs are issued by
Core, not taken directly from user input.

### Permission vocabulary v1

| Scope | Intended use | Mutating |
| --- | --- | --- |
| `miners.read` | Read bounded miner identity/health context | No |
| `events.publish` | Report namespaced module events | Append-only |
| `devices.read` | Read module-visible devices | No |
| `devices.control` | Operate approved generic devices | Yes |
| `power.circuits.read` | Read power metrics and relay reported state | No |
| `power.circuits.switch` | Manually switch one approved circuit | Yes |
| `cameras.read` | Read camera information/streams via permitted path | No |
| `cameras.control` | Operator-commanded camera actions | Yes |
| `valves.read` | Read valve position/telemetry | No |
| `valves.control` | Operator-commanded actuator changes | Yes |

These names are manifest permission **requests**. The future Module Manager
must persist the actual grants separately and deny ungranted scopes.
Neither `devices.control` nor `power.circuits.switch` grants OS root,
raw TCP discovery, access to other modules, or arbitrary shell commands.

For Power Control, the existing independent operator authorization and
single-command Tuya safety journal remain authoritative. Declared SDK scopes
cannot bypass them. Device-specific vendor secrets never enter the manifest.

## Stable Core API v1 (planned; not available in M0)

| API | Access | Contract |
| --- | --- | --- |
| `GET /api/core/v1/module/context` | Module service | Returns its own ID, granted scopes and API version |
| `GET /api/core/v1/miners` | `miners.read` | Paginated minimal inventory; no passwords/IP history by default |
| `GET /api/core/v1/miners/{id}` | `miners.read` | Minimal one-miner facts |
| `POST /api/core/v1/audit/events` | `events.publish` | Validated append-only module event |
| `GET /modules/{slug}` | Browser user via Core | Module UI via authenticated reverse proxy |
| `/api/modules/{slug}/...` | Browser via Core | Module-specific authenticated endpoints |
| `GET /internal/health` | Core to module | Readiness, never changes electrical state |

The future Manager verifies route scope, administrative approval, actual
user access and explicit user intent for every mutation. Browser origin and
Host checking defend against CSRF, but are **not** substitute authentication.
A module must not be trusted to assert `asicadmin` by a self-supplied header.
The Core proxy must overwrite any forwarded identity headers.

## Module lifecycle (planned; not yet implemented)

```text
NOT_INSTALLED
      │ install (validate + stage, no execution)
      ▼
INSTALLED_DISABLED
      │ enable (administrator consent, health checks)
      ▼
   ENABLED
      │ disable (stop new operations; reconcile active ones)
      ▼
   DISABLED
      │ uninstall (preserve data by default)
      ▼
NOT_INSTALLED
```

Failures `INCOMPATIBLE`, `UNHEALTHY`, `UPGRADE_FAILED` are operational
statuses, not permission to autostart. Upgrades must be per-module,
transactional, with rollback. Disable removes menu/routes and stops
module jobs but retains configuration/audit and never cancels a real
electrical command with an implicit retry.

## API versioning and compatibility

- Manifest v1 is frozen for the 0.12.x implementation series.
- Core API 1.x is explicitly compatible only where declared by module.
- Incompatible major versions fail installation before executing code.
- Unknown manifest fields and unrecognized permissions fail closed.
- The module package digest, author signature and permissions confirmation
  are specified for M2/M3 (the M0 parser does not verify signatures).

## M0 acceptance

- Both Power and Camera examples pass `read_manifest` without executing
  plugin code.
- Reserved/foreign routes, external socket targets, duplicate permissions,
  invalid JSON, oversized files and symlinked manifests are rejected.
- Test: `PYTHONPATH=app python3 -m unittest tests/test_module_sdk_manifest_v1.py -v`
  or existing GitHub Actions full unittest discovery.
- Existing Core tests and production deployment are unchanged.

## Next milestone: M1

Build a **disabled-by-default registry** with immutable ID, slug, version,
state, granted scopes, health and navigation definitions. M1 acceptance:
Core works with an empty registry, modules do not import Python into Core,
no module gets enabled by installation, and Telegram/ASIC operations are
unaffected. Build Manager UI only after state transitions have tests.

**No physical device command or server migration is part of M0.**
