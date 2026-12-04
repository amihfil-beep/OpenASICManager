# OpenASICManager 0.12.0 — M4 Power Module Compatibility Bridge

**Status:** development-only M4a; not the final physical Power module.  
**Production:** OpenASICManager 0.11.2 untouched.  
**Prerequisites:** Module SDK M0, registry M1, package trust M2 and lifecycle M3.

## Goal

Convert Tuya Power from a hard-coded optional page to a registered
capability while retaining the existing, proven physical control behavior.

**Permanent Core:** ASIC discovery, monitoring, schedules, control,
audit, Telegram and basic administration.

**Optional module:** Power Control, including Tuya/Smart Life vendor API.
Other modules can independently integrate cameras, valves and controllers.

## M4a behavior implemented in this branch

There are three explicit configuration modes.

| POWER_MODULE_MODE | UI, API and service behavior |
| --- | --- |
| `legacy` (**default**) | Same `/power`, `/api/power/devices`, `/api/power/control/execute` as 0.11.2. No module registry required. |
| `module` | Read requires ENABLED `org.openasicmanager.power` registry state and `power.circuits.read` grant. Switch requires additionally `power.circuits.switch`, current `POWER_TUYA_CONTROL_ENABLED` and explicit `POWER_MODULE_DISPATCH_APPROVED=true`. No silent fallback to legacy. |
| `off` | Power page and API unavailable; ASIC/Telegram unaffected. |

Unknown modes fail closed. `POWER_MODULE_DISPATCH_APPROVED` defaults **false**.

### URL compatibility

- Old `GET /power` remains supported.
- Old `GET /api/power/devices` remains supported.
- Old `POST /api/power/control/execute` remains supported.
- When and **only when** module mode is enabled:
  - `GET /modules/power`
  - `GET /api/modules/power/devices`
  - `POST /api/modules/power/control/execute`

New URLs call the same existing web handlers. In module mode, the Power UI\nuses the canonical namespaced API paths, while legacy routes remain\ncompatible aliases. In legacy mode, the original UI paths are unchanged.
There is no second Tuya sender and no HTTP redirect of mutating POST.

The existing Nginx Basic Auth user `asicadmin`, loopback/Host/Origin checks,
strict circuit names `1.1`–`1.30`, JSON limits, single-action IPC
and HTTP status mapping remain intact.

The existing `request_tuya_switch` continues to connect to the original
privileged root worker. It is the *only* physical command implementation
and retains the durable `SEND_STARTED` / `UNKNOWN` journal, one POST,
cloud readback and manual reconciliation. This branch does not send
a single electrical command.

### Menu behavior

- In legacy mode, the existing `Электропитание` nav link remains `/power`
  with `POWER_DEVICES_ENABLED=true`.
- In module mode, the link points to `/modules/power` only if the
  registry grants `power.circuits.read` and state is ENABLED.
- No nav link in disabled or unavailable module states.
- The Core's `Модули` link always remains visible.

### Module registry gate

The Power adapter reads only a sanitized subset from the existing
`module_registry` and `module_runtime` tables. It requires:
- Exact immutable ID `org.openasicmanager.power` and slug `power`.
- Valid SDK v1 manifest with version matching the registry.
- Runtime state `ENABLED`, recorded publisher and signed-package digest.
- Permission grants that are both unique and declared by the manifest.

Malformed or unavailable SQLite state denies access in module mode.
There is no fallback to `legacy`.

This is **compatibility integration**, not proof that the module package's
binary has been attested or that an independently hosted Power service has
been installed. The Core still handles Tuya device API and its web UI.

## Critical remaining work before enabling POWER_MODULE_MODE=module

1. **Artifact-to-executable binding:** systemd ExecStart must use only
   verified signed installed content with immutable versioned directories.
2. **Isolated Power service:** run UI and non-privileged logic under
   dedicated `oam-power` identity; Core must verify Unix SO_PEERCRED,
   service health and granted permissions on every routed operation.
3. **Human identity:** forwarded operator must be tied to the verified
   Nginx/Core session; external modules cannot invent `asicadmin`.
4. **Safe interlock:** existing root Tuya worker remains the sole
   sender. Third-party module processes must never receive its socket
   group membership, raw Tuya credentials or direct worker access.
5. **Lifecycle:** disable new requests, allow in-flight electrical journal
   to finish or stay UNKNOWN; do not retry an uncertain electrical command.
6. **Migration:** independent backup of current Tuya cache, private credentials
   (without exposing them), action journal and current 0.11.2 release.
   Test new modes and rollback on a separate environment first.
7. **Acceptance:** confirm existing /power behavior, 29-known inventory,
   1 missing/unavailable circuit, OFF/ON only following user-approved
   manual physical action and site readiness.
8. **Operational publication:** update the transactional upgrader and
   release version only after runtime/rollback checks are complete.

Never enable module physical dispatch merely because the registry state is
ENABLED. The explicit second gate intentionally requires a separate
production change after the security and lifecycle acceptance.

## Regression contract

`tests/test_power_module_cutover_m4.py` checks:
- legacy behavior with no module DB;
- no module routes in legacy;
- missing/disabled/pending module denies access;
- read-only module cannot switch power;
- MODULE mode command blocked until separate dispatch approval;
- approved command uses exactly the existing dispatcher once;
- spoofed admin, Host, Origin and untrusted peer denied;
- OFF/unknown mode denies all Power access;
- ASIC and Telegram routers remain registered.

Existing Tuya worker, journal and cloud protocol unit tests continue unchanged.

## Release status

This branch is **not installable as a final 0.12.0 release**.
No changes are to be deployed to the current production server before
the remaining M4 acceptance gates and a separate supervised rollback test.
