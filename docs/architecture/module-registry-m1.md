# OpenASICManager 0.12.0 — M1a Module Registry

**Status:** implementation candidate. No production deployment.  
**Baseline:** installed Core 0.11.2; ASIC, Telegram and current Tuya power UI unchanged.  
**Depends on:** Module SDK M0 manifest contract.

## Shipped in M1a

- A Core-owned SQLite table `module_registry` with immutable module ID,
  unique slug, version, display name, vendor, manifest and timestamps.
- Exact module state `INSTALLED_DISABLED`. A registry write NEVER starts a
  worker, grants permissions, injects navigation entries or mounts routes.
- Root-only CLI `scripts/openasicmanager-modules` for registering a previously
  validated local manifest, reading records and removing disabled metadata.
- Admin read-only `/modules` page and `GET /api/modules` catalog.
- A permanent **Модули** navigation link in Core dashboard; the manager page
  returns HTTP 403 to users other than the existing `asicadmin` principal.
- Optional catalog schema startup is fail-open for Core: failure to initialize
  module metadata does not stop ASIC monitoring/scheduler/Telegram startup.
- Safe public list excludes local socket, plugin manifest secrets, credentials
  and raw permission details.

## Design constraints

No third-party process is imported or executed, no module routes are activated,
and no vendor network requests are made. The existing Power Control 0.11.2
remains a built-in runtime until migration stage M4.

All M1a records are metadata. An installed module does NOT become an active
extension merely because it appears in the list. The interface explicitly
labels M1 as read-only and does not display misleading Enable buttons.

The only mutations in M1a occur through the root-only local CLI:
```bash
sudo python3 scripts/openasicmanager-modules list
sudo python3 scripts/openasicmanager-modules register docs/architecture/examples/power.module.json
sudo python3 scripts/openasicmanager-modules remove org.openasicmanager.power
```
The example registration only stores a manifest. It does NOT control or
change Tuya hardware, cloud credentials, service startup or routes.
**Do not run these commands against production before an approved release.**

The registry table shares the Core database to ensure SQLite backup/restore
coverage and transactional uniqueness. It uses no existing ASIC or Telegram
tables and does not require Core's DB schema to be rewritten.

## Isolation / authorization

Browser list access is checked against localhost reverse-proxy connection,
exact public host and Nginx-authenticated username `asicadmin` as used by
the existing power feature. This relies on the deployed Nginx boundary
overwriting the identity header and denying direct access to localhost
upstreams; M2 must audit this boundary before allowing browser mutations.

A registered manifest is only a capability *request*. No process can request
its grants, no permission token exists and no module host proxy exists yet.

## Next planned work: M1b + M2

1. M1b — metadata updates, package compatibility checks, health states, UI
   of future installation and configuration (still no runtime execution).
2. M2 — scoped service-to-Core API, reverse proxy and security tests; enabling
   a module must be a separate explicit approved action.
3. M3 — installation, upgrade and rollback; package signature validation.
4. M4 — migrate Tuya module without electrical behavioral changes or implicit
   switching.

The Core base features are immutable product capabilities:
ASIC control, miner scheduler, monitoring, Telegram and audit remain installed
and available regardless of module state.

## Acceptance

- M0 manifest negative-case tests and M1 registry tests pass.
- Full GitHub Actions CI green; non-empty + empty catalog scenarios.
- Unique ID/slug enforcement; repeat register rejected; metadata removal
  possible only in disabled state.
- Registry startup failure does not stop Core.
- No new POST/PUT/PATCH/DELETE HTTP module routes.
- No module process/worker/network activity during install or test.
- No production deployments of 0.12.0 until a later full release milestone.
