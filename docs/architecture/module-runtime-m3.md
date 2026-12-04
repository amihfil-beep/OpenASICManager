# OpenASICManager 0.12.0 — M3 Isolated Runtime Lifecycle

**Status:** development candidate; GitHub only, no production deployment.  
**Production server:** OpenASICManager 0.11.2, unchanged.  
**Scope:** sandboxed service lifecycle proof using a non-hardware camera demo.

## Non-negotiable Core boundary

ASIC discovery/control, monitoring, scheduling, Telegram, authentication,
backup and audit remain permanently in OpenASICManager Core.
Modules are optional manufacturer API extensions and can be absent, disabled,
unhealthy or removed without disrupting the Core.

## Implemented in M3

### Isolated systemd unit review and supervision

`module_sdk.supervisor` recognizes only namespaced units:
`openasicmanager-module-{slug}.service`. It refuses arbitrary unit names,
requires exactly matching dedicated operating-system users/groups
(`oam-{slug}`), and validates systemd properties:
NoNewPrivileges, ProtectSystem=strict, ProtectHome, PrivateTmp.
Units must have a trusted on-disk fragment at
`/etc/systemd/system/openasicmanager-module-{slug}.service`.

A service can start only after explicit administrator-driven preflight.
A failed start or health check attempts to stop the unit, returning a
refused/uncertain result. No automatic retry occurs.

**Important:** this validates the separately provisioned systemd unit;
it does not bind that unit's ExecStart executable to bytes within the
signed ZIP. The M3 demonstration therefore permits only the explicitly
reviewed, read-only `cameras` demo. Generic third-party package execution
is intentionally **not available**.

### Unix socket health / identity

`module_sdk.health_transport` sends only a bounded
`GET /internal/health` over the module-specific Unix socket.
The peer is checked using kernel SO_PEERCRED against the dedicated module
service UID. The reply must be a strict small HTTP/JSON document with the
expected module slug and `healthy: true`.

No browser-asserted user header is trusted as service identity. This probe
never sends a power command or calls a camera API.

### Persistent runtime ledger and recovery

Separate SQLite `module_runtime` state records do not modify ASIC tables:

```text
INSTALLED_DISABLED (metadata)
         |
         v
     PREPARED
         |
         v
    ACTIVATING ---- health failure ---> RECOVERY_REQUIRED
         |                                    |
         v                                    v
      ENABLED ---------> DISABLING ------> DISABLED
```

All transitions use compare-and-swap updates. Unexpected process crashes
leave `ACTIVATING`, `DISABLING` or `RECOVERY_REQUIRED` for administrator
inspection and **never automatically retry** an action.

SQLite triggers block metadata updates/deletions when a module is active
or its transition is unresolved. A disabled runtime record must be
explicitly discarded before removing the module metadata.

`module_registry.controller` verifies that the staged archive still has
a valid publisher signature and the *exact manifest* registered in Core.
Only a root-authorized administrative operation can prepare the module,
and permission scopes must be within its declared and specifically
approved set.

### Working demonstration scope only

`examples/modules/cameras_demo/service.py` is a distinct, standalone
health-only Unix server. It imports no OpenASICManager application code
and has no hardware integration. Its sample systemd unit uses the separate
account `oam-cameras`, restricted filesystem access and AF_UNIX-only networking.

The root CLI `scripts/openasicmanager-modules` now exposes:
- `prepare-demo ARCHIVE SIGNATURE --slug cameras --grant cameras.read --approve asicadmin`
- `activate-demo ARCHIVE SIGNATURE --slug cameras --confirm-activate`
- `disable-demo --slug cameras --confirm-stop`

**Do not run these commands on the live server.** They are designed for a
dedicated test VM with manually provisioned unit, service identity,
trusted publisher public key and staged signed package. There is no
automatic service installation from a ZIP.

For safety `module_registry.controller` **hard-rejects** every module
except the non-hardware `cameras` demo for activation, including
`org.openasicmanager.power`. The current Tuya daemon is not targetable
under any module service name in this release candidate.

## Remaining M3/M4 gates before production

1. **Artifact-to-executable integrity:** installer must extract only a
   signed reviewed package into an immutable versioned directory with
   atomic symlink switch and rollback; supervisor must attest the unit's
   ExecStart target and runtime hash before starting it.
2. **Authenticated module reverse proxy:** Core must route module UI and
   APIs only after verifying module service identity, enabled state,
   approved grants and actual human authorization. All browser identity
   headers must be overwritten by Nginx/Core.
3. **Per-module permissions:** persist grants with administrator-approved
   transitions; policy tests exist but there is no generic public Core
   Module API or device-control bridge yet.
4. **Power transition:** preserve legacy `/power` and
   `/api/power/control/execute` temporarily. New isolated Power module
   must not gain control of the existing Tuya worker simply by belonging
   to a Unix group. An authenticated operator action must be propagated
   to the privileged worker with independently verified identity.
5. **Electrical safety:** retain existing `SEND_STARTED` / `UNKNOWN`
   journal, single POST, post-command readback, manual reconciliation
   and no automatic restart/stop of real circuits during module lifecycle.
6. **Test and rollback:** verify module disable does not stop ASIC or
   Telegram, acceptance of HTTPS/Nginx authorization boundary, staged
   migration with backup and rollback, and a supervised real manual ON/OFF
   only if operator explicitly authorizes it.

Known absence of Tuya circuit **1.15** remains expected; no attempted
switching or auto-repair is permitted during migration.

## Acceptance and tests

- `tests/test_module_supervisor_m3.py`: preapproved unit only,
  health checks and failed-start rollback.
- `tests/test_module_health_transport_m3.py`: kernel peer identity,
  strict HTTP and bounded reply.
- `tests/test_module_demo_m3.py`: independent demo process, restricted
  unit and no camera API/control execution.
- `tests/test_module_runtime_ledger_m3.py`: durable CAS transitions,
  startup isolation, registry update/delete guards, recovery.
- `tests/test_module_controller_m3.py`: signed preparation scope,
  explicit admin authorization, physical Power hard rejection,
  success/failed-stop state transitions.
- Full existing Python regression and CI acceptance must pass.

The proof of concept does **not** make arbitrary signed ZIP packages
automatically installable or authorize manufacturer actions.
