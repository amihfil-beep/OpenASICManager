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

## M4d/3 — pinned systemd unit preflight (read-only)

A new `module_sdk.power_unit_contract` inspector queries precisely the `openasicmanager-module-power.service` systemd unit. It requires a dedicated `oam-power` user/group, root-controlled unit path, strict filesystem/home and device protection, empty capabilities, no automatic restarts, and a **digest-pinned** `ExecStart` pointing to `/opt/openasicmanager/module-exec/power/<package-sha256>/main.py`.

This is a *policy contract for a future, independently provisioned executable tree*. The path is not yet created and **must not** be inferred from M4c's root-only staging directory. Unit status is only inspected: this component never starts, stops, enables, installs or modifies a service. The helper `require_stopped_and_pinned` refuses to proceed unless the unit is both inactive and consistent with the expected digest.

The contract intentionally does not claim that a systemd unit's `ExecStart` string proves the package signature. Before execution, a privileged installer must prepare and independently verify the exact immutable runtime tree, ensure that its interpreter and imports are pinned, close symlink/TOCTOU windows, establish the module UID/socket permissions, and define a crash-safe systemd rollout. The existing journal remains `STAGED`/`RECOVERY_REQUIRED`; no automatic activation or rollback occurs.

**Operation restriction:** Power dispatch remains disabled and production 0.11.2 untouched. The present stage delivers testable *preconditions*, not a completed M4d/3 activation executor.

## M4d/3 — sealed runtime export (staging only)

`module_sdk.power_runtime_export.export_power_runtime` now prepares a separate version-pinned runtime tree from the fully inspected owner-only installation. The parent trust anchors must be created by an administrator before export. They are never automatically repaired or replaced:

- `/opt/openasicmanager/module-exec`: owner root, group root, mode `0755`.
- `/opt/openasicmanager/module-exec/power`: owner root, group of the dedicated module service, mode `0750`.
- `/opt/openasicmanager/module-exec/power/<SHA256>`: owner root, group of the module service, mode `0550`.
- Extracted files: owner root, group module service, mode `0440`. Modules never own their runtime code and cannot modify it.
- The export verifies package integrity before copying, computes each copied file digest against M4c's signed install inventory, preserves the evidence index and uses a locked content-addressed, non-overwriting publication. It makes no systemd calls or device commands.

The executable entrypoint is **not yet approved or activated**: the copied package still needs independent security review, verified interpreter/import resolution, crash-safe systemd rollout, and operational readiness checks. A successful export only means that expected bytes were copied into a read-only, digest-named tree. No assertion is made that any arbitrary signed third-party Python file is safe to execute. The earlier `systemd` inspector remains read-only.

M4d/3 currently implements staging and policy gates, not a fully operational version switch. A critical acceptance gate is that the service cannot write to its code tree, cannot trigger manufacturer APIs by default, and cannot automatically retry an uncertain actuation.

## M4d/4 — Runtime integrity, inspected service readiness preconditions, rollout preview

`power_runtime_integrity.verify_power_runtime` independently verifies the exported version (root/group modes, no symlinks or extra/missing files, and hashes of every payload file). This is separate from verifying the root-only source and copying bytes into the export tree. It remains a point-in-time check: deployment must protect against filesystem TOCTOU and explicitly review the Python interpreter, dependencies and import paths before execution.

`power_unit_contract.inspect_power_unit` can now inspect either stopped or running state. The stopped-only gate still requires `MainPID=0`; an active service needs a nonzero PID. The inspector does not start, stop or alter the unit.

`power_rollout_preview.build_power_rollout_preview` requires one matching, durable `STAGED` operation, checks the candidate and optional previous exported runtimes, refuses a stale UUID or an uncertain operation, and verifies the stopped digest-pinned unit using an explicitly supplied read-only inspector. Its output documents a proposed sequence, but its result explicitly marks `ready_to_execute=False` and `service_action=NONE`, with no automatic rollback or hardware dispatch. No implicit default systemctl runner is available.

**Still blocking a real release:** independently audited executable source, Python `-I` import resolution, closure of TOCTOU windows, a privileged installer and verified unit content, lifecycle transaction and server-side readiness, rollback/recovery in staging, then Tuya fake-device acceptance. No automatic hardware control is allowed under these components.

## M4d/5 — durable simulated service start and readiness (fake only)

`module_sdk.power_activation_simulation` implements a deliberately narrow fake service simulator. It **does not** invoke systemd, import packaged code, send IPC requests or perform hardware operations. The adapter is restricted to the exact built-in `MemoryPowerService` class; external implementations cannot be injected.

A separate SQLite journal in `module_sdk.power_storage.activation_simulation.repository` records a `RUNNING` attempt **before** the first fake action. It enforces unique operation IDs and refuses all replays, including successful ones. On fake start/health failure, the simulator attempts to stop only its in-memory fake service, records `RECOVERY_REQUIRED`, and does not claim that a real service was rolled back. An interrupted attempt remains `RUNNING` in the durable ledger and is blocked on replay.

Successful simulation records `PASSED`, but leaves the real version-selection ledger in `STAGED`, preserves the current package digest, and explicitly reports `actual_version_changed=False`, `hardware_dispatch=False` and `service_action=SIMULATED_ONLY`.

**Before enabling actual start/stop**: create a separately reviewed privileged executor that verifies the exact systemd unit and binary/import dependencies; atomically fences Core dispatch, durably records `ACTIVATING` before start, checks real readiness/PID and reconciles failures. A real rollback cannot be inferred from this simulated success and must pass independent staging acceptance.

## M4d/6 — opt-in, single-attempt staging systemd executor (not production)

`module_sdk.power_staging_activation.activate_staging_power` now implements the minimal **staging-only** service start sequence. A deliberately injected runner is required; the function has no implicit `subprocess.run` fallback. The administrator must provide a matching `STAGED` operation, the exact approved digest, explicit `staging_attested=True`, explicit `dispatch_fenced=True`, an authenticated readiness callback, and an independent pre-provisioned digest-pinned systemd unit.

Before the first mutating command, candidate and rollback runtime trees are verified, the systemd unit must be stopped and pinned to the exact candidate digest, and the separate `power_storage/staging_activation/repository.py` SQLite ledger durably records `STARTING`. This ledger allows only **one** activation operation for the service until future reviewed reconciliation. The only possible systemd mutation is `systemctl start openasicmanager-module-power.service`; it is invoked once with an argument array and no shell.

On an acknowledged start, the executor checks unit sandbox eligibility, active state, a nonzero MainPID and caller-supplied service readiness. On positive acceptance it records `READY`, but **does not** change the production version-selection ledger, grant Power permissions or enable manufacturer dispatch. On failed/uncertain start or readiness it records `RECOVERY_REQUIRED` and **does not automatically stop, retry or roll back**, because an inconclusive start may still have created a running service. An interrupted attempt stays `STARTING`, and retries remain blocked.

Safety conditions NOT yet implemented: a trusted host/production-versus-staging attestation (the boolean flag is caller-provided, not hardware-enforced), verified launcher/import chain and TOCTOU defenses, a concrete authenticated readiness probe, actual reconciliation and manually approved rollback, and integration into the Core lifecycle. Therefore **do not deploy or invoke this executor on the production server**. Its tests use an injected fake systemctl runner only. The physical Tuya interface remains BLOCKED.

## M4d/7 — manual staging recovery, no automatic rollback

The recovery component `module_sdk.power_staging_recovery` adds a separate reviewed operator workflow:

1. `inspect_staging_recovery` reads an existing activation attempt and inspects the exact digest-pinned Power systemd unit without changes. A changed/untrusted unit or inconsistent PID is rejected.
2. `stop_staging_power_for_recovery` requires `asicadmin`, explicit staging and dispatch-fenced attestations, a pre-existing activation record and an explicitly injected systemctl runner. It reserves a **single** `STOP_PENDING` attempt in its own SQLite recovery journal **before** sending any stop command. If the service is already off, it still verifies the stopped state without sending stop.
3. For an active, verified unit it issues only `systemctl stop openasicmanager-module-power.service` once. It then verifies the stopped unit has `MainPID=0`. Success is recorded as `STOP_VERIFIED`, failure/uncertainty as `MANUAL_REVIEW`. An interrupted recovery stays `STOP_PENDING`, with no automatic retry.
4. Neither state erases the original activation record, changes a production active-version pointer, starts the previous version, touches ASIC/Telegram or enables Power dispatch. The immutable recovery journal also prevents repeated stop operations on a new operator invocation.

**Manual rollback is intentionally not an automatic systemd start**. To return to a previous version, an administrator must review the state, approve the exact previous digest, provision the pinned systemd unit, and validate both target runtime and readiness in a separate staging procedure. Never treat `STOP_VERIFIED` as proof that the previous version has been activated.

### Decision gate

Do not use the code on the production 0.11.2 instance. Before staging integration acceptance, separately attest the host identity, installer authority, audited module entrypoint and Python import behavior, filesystem integrity/TOCTOU resistance and authenticated readiness. Only after these gates pass can a staging server be prepared; physical Tuya commands remain disabled.
