# M4d — pinned-version preflight (stage 1)

## What is delivered

`module_sdk.runtime_binding.verify_installed_version` verifies the exact content-addressed installation path `<root>/<slug>/<sha256>` before it may be considered for a future activation decision. It checks root/slug/version directory ownership and modes, refuses symlinks, requires the install evidence document, verifies the expected slug and digest, walks every installed file and checks all SHA-256 values, rejects unknown/missing entries and prevents execution.

These are deliberately point-in-time checks. They do **not** make a writable filesystem cryptographically immutable. Opening verified files again by path after verification is a TOCTOU gap unless the service uses an independently pinned immutable artifact/mount with trusted ownership.

## Mandatory gaps before M4d runtime activation

- Current M4c directories are root-owned mode 0700 and payload files 0400. The `oam-power` service cannot read these files as-is. That is a deliberate installation-only state, **not an execution-ready layout**.
- Design an integrity-preserving, privileged release preparation step to expose the reviewed artifact read-only to a dedicated service identity, with no mutable symlinks.
- Bind a reviewed systemd `ExecStart` to an exact pinned runtime version, validate sandbox parameters and ensure the service has zero implicit Core/Tuya startup dependencies.
- Define a durable activation/rollback transaction and reconcile crash-uncertain states before re-enabling any version. No automatic replay.
- Add health-readiness acceptance and explicit operator approval. `POWER_MODULE_DISPATCH_APPROVED` stays false.
- Complete signed executable package acceptance and staging tests before enabling any physical ON/OFF operations.

## Operational guarantee

The implementation does not call `systemctl`, create a systemd unit, launch scripts or access manufacturer APIs. It does not change installed OpenASICManager 0.11.2 or any real power equipment.

## M4d/2 — durable version selection proposal

The new `module_sdk.power_activation_plan.prepare_power_version` validates the candidate and, if present, the rollback version using the full M4d/1 file integrity check, then writes a single-flight `STAGED` proposal to `module_sdk.power_storage.version_selection.repository`.

- SQLite `BEGIN IMMEDIATE` serializes proposals; the same module may have only one unfinished proposal. The candidate hash, prior hash and unique operation UUID are persisted.
- Administrator identity `asicadmin` is required. The result explicitly reports `service_action=NONE`, `hardware_dispatch=False` and `requires_manual_activation_review=True`.
- In-flight or crash-uncertain requests can be moved to `RECOVERY_REQUIRED`; no automatic activation, reattempt or rollback is permitted.
- An administrator can discard a merely staged and never-activated proposal using the exact UUID. An uncertain proposal cannot be discarded through that API.
- No active-version pointer is modified. No systemd service unit, current symlink, executable file permission or Power dispatch setting is changed.

**Important:** this is a persistent proposal/fencing layer, not a fully implemented activation and rollback executor. Before accepting M4d, a privileged installer must prepare a pinned read-only executable mount under the dedicated service identity, bind audited systemd settings to that exact version, and implement an explicit recovery protocol with readiness tests. Until then, M4d/2 is dry-run only.
