# OpenASICManager 0.12.0 — Signed Modules and Runtime Security Foundation

**Branch:** `feature/0.12.0-signed-runtime-foundation`  
**Status:** implementation candidate; developer testing only, **no production deployment**.  
**Dependency:** Module Platform Foundation M0/M1 (PR #156–#158).

## Product rule

The Core **always** operates ASIC miners, scheduler, telemetry, Telegram,
authentication, backups and audit. Power Control (Tuya), CCTV cameras, valves,
controllers, vendor API integrations and reports are opt-in modules. Modules
must not import third-party code inside the OpenASICManager Core process.

## Package security chain

1. Module publisher creates an Ed25519 keypair **offline**, keeps the private
   key local and private (0600), and distributes only its public key.
2. Publisher produces a ZIP with strict `module.json` and files allowed by
   `module_sdk.package.inspect_package`.
3. Publisher signs a domain-separated digest of the *entire ZIP*, binding the
   signature to the module ID and publisher ID:
   `OpenASICManager Module Package Signature v1`.
4. Server administrator explicitly registers the public key in a root-owned
   0600 trust file with exact allowlisted module IDs.
5. The root-only verification checks the package structure, ZIP digest,
   detached Ed25519 signature, publisher key and module authorization.
6. Only a **verified** ZIP can be copied into a private root-owned vault,
   with exclusive creation, no replacement of existing packages.
7. **Staged does not equal installed or enabled**. No ZIP contents are
   extracted or executed; no new API routes, service credentials or
   permissions are granted.

This solves publisher authenticity and content integrity. **It does not
prove the extension's code is safe**; runtime isolation and administrator
permission grants are separate gates.

### Trust configuration contract

Path: `/etc/openasicmanager/module-publishers.json`. Owner root, mode 0600,
one hardlink. No symlinks. The public key is base64-encoded raw Ed25519
32 bytes. Trust is restricted by module ID.

Schema example (values shown are document shape, not live trust keys):

```json
{
  "schema": 1,
  "publishers": [
    {
      "id": "org.openasicmanager",
      "public_key": "base64-encoded-32-byte-public-key",
      "module_ids": ["org.openasicmanager.power"]
    }
  ]
}
```

A future admin UI must present publisher name, key fingerprint and requested
scopes for explicit confirmation. Unknown publishers and signatures cannot
trigger staging or execution.

### Detached signature contract

`schema` = 1, `publisher`, `module_id`, lowercase `sha256` of the ZIP,
and `signature` base64 Ed25519 64-byte signature. JSON with duplicate keys,
oversized files or insufficient permission isolation is rejected.

### Signing utility

`scripts/openasicmanager-module-sign`:

- `keygen --private ... --public ...`: creates a private PEM and public key
  in base64; both files created exclusively at 0600.
- `sign --private ... --archive ... --publisher ... --output ...`:
  signs the inspected archive, refuses unsafe private keys and refuses to
  replace existing signatures.

The exact publisher name must exist in the *administrator-owned* trust store
and be allowed for the target module ID; the signer cannot grant trust.

### Server validation/staging utility

`scripts/openasicmanager-modules` now supports root-only:
- `inspect ARCHIVE` — structure and SHA256 only, untrusted.
- `verify-signed ARCHIVE SIGNATURE` — publisher signature and trust chain.
- `stage-signed ARCHIVE SIGNATURE` — copy to private vault and re-verify
  after the copy, without extraction or execution.

Vault default: `/var/lib/openasicmanager/module-packages`, mode 0700,
per-module private directory 0700, immutable filename based on package SHA256,
archive mode 0600, duplicate content cannot overwrite existing files.
A tampered staged archive fails reverification.

The production installer must verify *again* immediately before activation,
check the compatibility and approved grants, and perform a transactional
rollback if service health checks fail. It does **not** yet exist.

## Permission policy contract

`module_sdk.permissions.authorize_module_call()` is a pure, deny-by-default
security policy. It requires independently verified Unix peer identity,
exact module ID, enabled state, a declared scope and an independently granted
scope. Mutating scopes additionally require authenticated administrator and
explicit confirmation.

Example separation:
- Camera integration with `cameras.read` cannot switch a Tuya breaker.
- `power.circuits.switch` in a signed manifest does not authorize actual
  switching without a separate approved grant and human action.
- Any disabled module, unknown scope or unverified peer is refused.
- The existing Tuya worker remains authoritative for relay interlocks,
  readback, journal, UNKNOWN-state reconciliation and single POST behavior.

No principal verification transport, grant database or runtime proxy has yet
been wired to this pure policy function: do not infer working service-to-Core
authorization from these unit tests alone.

## Runtime and electrical migration — explicit gates

| Milestone | Current state | Before real operation |
| --- | --- | --- |
| M2 signed publisher packages | Implemented in branch, CI-tested | Trust key enrollment procedure and operational key rotation |
| M2 permission decision engine | Implemented as pure contract | OS peer check, Core service identity and persisted admin grants |
| M3 staged artifact vault | Implemented in branch | Installer, activation, shutdown, health rollback and audit integration |
| M3 isolated runtime | **Not yet enabled** | systemd sandbox, per-module users, Unix socket proxy, grants |
| M4 official Power Control module | **Not migrated** | no changes to legacy URL or Tuya worker until supervised acceptance |
| M5 external developers | Contract + signer tool | Signed sample module, developer guide, isolated runtime acceptance |

The installed 0.11.2 controls ASIC and Tuya exactly as before. No device
switching is performed in this security foundation.

## Test coverage

- `tests/test_module_package_signatures.py` — tampering, wrong key,
  unauthorized publisher/module ID, key modes, duplicate JSON and signature.
- `tests/test_module_package_staging.py` — private vault, existing package
  non-overwrite, tampered archive and failed trust staging.
- `tests/test_module_permission_contract.py` — denied scopes, user checks,
  read-only cross-module separation and admin confirmation.
- `tests/test_module_publisher_cli.py` — keygen/sign/verify roundtrip.
- All existing ASIC, Telegram, Power and Core regression suites must continue
  to pass without modifying their real control behavior.

## Operational limit

This package is not released to the server and is not the final 0.12.0
Module Platform. Do **not** enable or automatically import externally
provided ZIP archives merely because they have valid signatures.
