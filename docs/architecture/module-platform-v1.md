# OpenASICManager 0.12.0 — Module Platform / SDK v1
**Status:** architecture proposal; not implemented.  
**Baseline:** installed 0.11.2 (cleanup branch `cleanup/0.11.1-power-legacy`).  
**First module:** Power Control (existing Tuya Cloud implementation).

## 1. Product decision

OpenASICManager Core remains useful on its own: ASIC inventory, polling, monitoring,
alerts, schedules, control jobs, users and operational history. Optional functions are
installed and enabled separately. The initial official extension is **Power Control**.

This design is inspired by the separation of applications in UniFi, **not** by its
implementation. Our module contract must allow downstream developers and forks to
add capabilities without modifying the Core codebase.

The first version supports **trusted, locally installed, signed/reviewed extensions**
with explicit administrator approval. A public app marketplace, arbitrary Python
packages imported into Core, downloading code from web pages, and automatic
remote updates are **out of scope**.

## 2. Current code verified in 0.11.2

| Concern | Current | Required change |
| --- | --- | --- |
| API mount | `app/app.py` imports and includes `create_power_devices_router()` | Runtime registers module routes through a stable registry |
| Navigation | `app/ui/dashboard.py` adds `/power` on `POWER_DEVICES_ENABLED` | Navigation sourced from enabled module manifests |
| Feature/config | Global `POWER_DEVICES_*`, `POWER_TUYA_CONTROL_ENABLED` flags | Module-scoped settings with env compatibility bridge |
| Tuya secrets | Root-owned `/etc/openasicmanager/tuya-cloud.json` | Remain private; never migrate into browser/Core DB |
| Tuya dispatch | Isolated local `openasicmanager-tuya-control.service` | Remain isolated; v1 adapter/proxy instead of Core import |
| Cache | Root-owned periodic Tuya snapshot, sanitized web view | Unchanged contract initially |
| Release upgrades | Transactional full Core replacement from `scripts/openasicmanager-upgrade` | Module install/update/disable lifecycle independent of Core upgrades |
| Recovery | Separate private SQLite journal for uncertain switching | Preserve fail-closed persistence across upgrades/restarts |

This is a **design-only** change. Do not silently relocate the currently working
power control in an upgrade or change live electrical behavior.

## 3. Module model

Module states:
`NOT_INSTALLED → INSTALLED_DISABLED → ENABLED → DISABLED → UNINSTALLED`.

Additional operational states are `UNHEALTHY`, `INCOMPATIBLE`, and
`UPGRADE_FAILED`; these do not erase the operator's selected enabled/disabled
setting. Installation must never implicitly activate a module.

Each module has:
- Immutable namespace `module_id` (e.g. `org.openasicmanager.power`).
- Version and `core_api` compatibility range.
- Display name, description, author and homepage.
- Declared UI navigation entries, routes and requested permissions.
- Own process/service when executing code or handling secrets.
- Own persistent state, export/import and upgrade plan.
- Health/readiness endpoint and optional audit integration.

An installed module is separate from an enabled module; disabled means no
functional UI navigation, no routable module API, and no active scheduler/worker
jobs. Its encrypted/private settings and audit history are retained.

### Minimal proposed manifest (YAML)
```yaml
schema: 1
id: org.openasicmanager.power
name: Power Control
version: 0.12.0
vendor: OpenASICManager
core_api: ">=1.0,<2.0"
kind: isolated-service
entry:
  route_prefix: /modules/power
  upstream: unix:/run/openasicmanager-modules/power/http.sock
navigation:
  - title: Электропитание
    path: /modules/power
    icon: plug-zap
permissions:
  - miners.read
  - power.circuits.read
  - power.circuits.switch
settings_schema: settings.schema.json
health:
  path: /internal/health
```

This manifest is **a draft contract**, not an already supported installer format.
The manager rejects unknown keys, path traversal, URL-based upstreams, reserved
route collisions, duplicate module IDs and ambiguous compatibility ranges.
The hash/signature of the *entire package* is verified before installation.
A module ID cannot be changed through update; rename requires explicit migration.

## 4. Core contract (Module API v1)

Core owns identity, authorization, navigation registry, audit/event ingestion,
module inventory and lifecycle. The module owns its implementation and business
data. Avoid direct imports across Core/extension boundaries.

The first API surface is deliberately small:

| Contract | Direction | Meaning |
| --- | --- | --- |
| `GET /api/core/v1/miners` | module → Core | Read-only bounded inventory; scoped permission |
| `GET /api/core/v1/miners/{id}` | module → Core | Minimal miner facts, not raw credentials |
| `POST /api/core/v1/audit/events` | module → Core | Append namespaced action/outcome event |
| `GET /api/core/v1/module/context` | module → Core | Effective module identity, version and capabilities |
| `/modules/{slug}/...` | browser → Core proxy → module | Authenticated module UI/API behind stable host |
| Module `/internal/health` | Core → module | Readiness/capability check; never power control |

The module API is **permission-scoped**; no API to read ASIC passwords,
Tuya credentials, arbitrary Core SQL, or to send undocumented miner jobs.
The Core proxy performs authentication and CSRF checks before forwarding
state-changing browser requests. Module-to-Core calls use short-lived
service credentials restricted to the exact module ID and granted scopes.

All extension routes are allocated **by Core** under
`/modules/{slug}` and `/api/modules/{slug}`. Modules must never register
arbitrary `/api/*`, `/health`, `/admin` or `/` paths.

The manager can stop routing new requests on disable. For dangerous actions
in flight, the worker finishes or records UNKNOWN; disabling cannot
silently cancel or retry electrical commands.

## 5. Runtime boundaries and risk controls

**Official first-party modules:** may initially share the Python repository
for development, but use the same public manifest, proxy and API contracts.

**Third-party modules:** run as separately supervised services/processes,
under dedicated Unix accounts with minimal filesystem/systemd privileges.
Core never `import`s untrusted module Python. No browser-injected
`<script>` or arbitrary iframe to steal Core credentials.

Security baseline:
1. Package signature + checksum validation; administrator approves requested
   permissions and enables the module explicitly.
2. Strict local Unix socket transport, OS peer verification, and
   trusted/replaced identity headers; modules cannot spoof `asicadmin`.
3. Per-module data and configuration directories with owner/mode checks;
   secrets are not in manifests, UI or general status APIs.
4. Requests to switch real power require authenticated action authorization,
   same-origin browser protection, and durable one-attempt journal.
5. Unknown dispatch outcome never triggers retry; maintenance tools can
   reconcile only following human confirmation.
6. Install/disable/update is audited and reversible; do not delete module
   data on disable.
7. No bulk electrical switching API in Module SDK v1.

The current working Tuya worker remains an independent privileged boundary.
Do **not** move its root-only secrets into an unprivileged general module
registry, nor allow a third-party module to call its Unix socket directly.

## 6. Module installation UX

Administrator opens `Settings → Modules`.

A module card shows publisher, installed version, minimum Core version,
requested permissions, status and health, actions Install / Enable /
Disable / Update / Uninstall. Actual buttons appear only when operation is
available. Display a concise warning for modules that can affect real
electrical power. A module is installed disabled.

Upgrade process:
1. Validate manifest, package hash/signature, compatibility and permissions.
2. Extract into a staging directory, perform offline preflight.
3. Save module data/config and current package version for rollback.
4. Gracefully stop only the affected module, **never** Core mining poller.
5. Atomically activate the new module instance.
6. Verify health, route scope and permission boundaries.
7. On failure roll back the module; Core must remain functional.

Do not uninstall/erase stored data automatically when a package is deleted.
An explicit separate `Purge data` command requires reauthentication and
a confirmation of the consequences.

## 7. First module — Power Control

Proposed identity: `org.openasicmanager.power`, slug `power`.

**Preserve observed production behavior**:
- Tuya fleet names `1.1`–`1.30`; circuit `1.15` is a known
  currently missing/offline issue, **not** a migration failure.
- Per-circuit ON/OFF manually initiated from web; no TOTP extra step.
- Existing Nginx-authenticated `asicadmin` may switch power;
  other users remain read-only unless explicitly granted permission.
- Relay status is reported by Tuya Cloud, not proof of contact position.
- Existing root-only Tuya secret, cache timer, single-command HTTPS sender,
  and durable SQLite UNKNOWN/reconciliation journal remain intact.
- No actions are issued during install, upgrade, disable, health check, or test.

Compatibility stage: keep public `/power` link and
`/api/power/devices` behind Core forwarding/redirects for one release
while new canonical paths `/modules/power` and
`/api/modules/power/devices` are introduced. A redirect must not
replay an ON/OFF POST. Preserve explicit operator confirmation.

Migration checks: snapshot existing module-specific config, keys (without
printing them), socket permissions, cache age, journal integrity,
29-present inventory and API monitoring. Verify that disabling the
module removes route/menu/worker access without affecting miners.

## 8. Suggested 0.12.0 delivery sequence

| Stage | Scope | Acceptance |
| --- | --- | --- |
| M0 — Contract | Manifest v1, permission names, wire schemas, incompatibility policy | Versioned docs + fixtures; negative validation tests |
| M1 — Registry | Immutable module records, install/enable/disable state, health, nav registry | Core boots when no modules exist; menu clean |
| M2 — Transport | Core-side local proxy, service identity, module auth and permission enforcement | Untrusted service cannot impersonate users or access Core internals |
| M3 — Lifecycle | Staged install/update/rollback and per-module ownership | Unhealthy module cannot break Core or monitor loop |
| M4 — Power adapter | Migrate existing UI, cache and worker behind registry/proxy | No change to real command semantics; can disable/re-enable safely |
| M5 — SDK | Minimal documented example extension + CI compatibility suite | Third-party sample works without editing `app/app.py` |
| M6 — Acceptance | Upgrade/rollback 0.11.2 → 0.12.0, disable/re-enable, real service read-only tests | Core & mining unaffected, no unsolicited Tuya POST |

No stage includes an automatic physical OFF/ON experiment. A real switch
requires separate operator initiation and on-site readiness.

## 9. Explicit non-goals

- Public marketplace, billing, subscriptions or automatic repository fetching.
- Plugin code executed inside Core process.
- Changing mining job control, existing miner authentication or DB schema
  to suit one extension.
- Arbitrary plugin access to root shell, Nginx, Docker socket or Core DB.
- Rewriting the whole frontend or replacing current Nginx Basic Auth in v1.
- Migrating every current Core feature to modules in 0.12.0.

## 10. Decision record / open items

**Proposed for approval:**
- Core + independently installable modules.
- One local trusted-module registry and one stable namespaced API.
- Isolated-service model for third-party code.
- Power Control as first official module, preserving today's UI behavior.

**To agree before implementation:**
1. Should installation of third-party packages be enabled in 0.12.0, or
   introduced after the official Power module proves the SDK?
   **Recommended:** SDK + official module in 0.12.0; third-party install
   enabled in 0.12.x after isolated-execution acceptance.
2. What administrator action should `Uninstall` perform by default?
   **Recommended:** remove package but preserve settings and history;
   data purge is a separately confirmed operation.
3. Should existing add-ons (e.g. extra notification channels and reports)
   be migrated now?
   **Recommended:** no; keep them on Core until the module SDK is stable.

This document authorizes no server deployment or new electrical command.
