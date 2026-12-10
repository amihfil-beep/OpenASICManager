# OpenASICManager 0.12.0 — M4d/M4e staging acceptance gate

Date: 2026-12-10. Status: **CODE PREPARATION / NOT DEPLOYED**.

## Implemented code-side checks

- Signed-install and digest-addressed runtime export; independent full-file hash/owner/mode checks.
- Staging-only, explicit and one-shot systemd start after a durable `STARTING` reservation. `READY` requires pinned systemd properties and a positive caller-provided health callback.
- Explicit manual recovery is read-only inspection followed, if operator chooses, by one durably recorded `systemctl stop` of the exact pinned Power unit. A crash or uncertain outcome blocks automatic retry. Recovery does not silently reselect an old version.
- Offline-only manufacturer simulator, including the physically absent circuit `1.15`, duplicate UUID handling and test circuit `1.1` (which must never be physically switched during acceptance).
- New Power IPC backend remains `BLOCKED`. Telegram, ASIC Core, and legacy Tuya worker remain separate.

## Blocking gates before real staging execution

1. **Dedicated isolated Linux test host** authorized by operator; no production host and no routes to physical Tuya devices or ASICs.
2. **Reviewed executable**: exact `main.py` and all imports must be audited and pinned. The current Module SDK manifest does not declare a trusted Python launcher, and exports from signed archives are not inherently safe to execute.
3. **Python isolation**: validate interpreter version, `-I` module lookup, dependencies, and immutable import closure; no module-controlled paths outside the checked tree.
4. **Strong host attestation and authorization**: the current `staging_attested=True` and `dispatch_fenced=True` are caller-provided flags, not independently verified evidence. Do not expose this entrypoint through UI, HTTP, or production background jobs.
5. **Root-owned immutable systemd unit + trust anchors**: verify unit file bytes, `ExecStart`, identity, privilege sandbox, service UID/GID, socket permissions and complete service data directories.
6. **Real authenticated readiness**: a local-only probe must verify service identity, correct digest, PID and expected API behavior; `systemctl is-active` or an always-true callback is not adequate.
7. **Crash and rollback rehearsal** on the isolated host: stop failures, restart/host crash, PID changes, leftover Unix socket, stale database, concurrent operators, re-entry.
8. **Separate operational decision** before any real switch: no tests on actual Tuya circuits, especially `1.1` powering ASIC-081, until reviewed live actuation design and an explicit authorization.

## Next human control point

Request permission and host parameters for an **isolated staging VM without physical device access**. After that, configure trust anchors and test a reviewed offline-only daemon. Do not merge the stacked draft PRs or deploy to OpenASICManager production merely because CI passes.

## Known limitations

No end-to-end physical rollout, no production activation, no installation performed on a test or production host in this PR. A verified `STOP_VERIFIED` result is not a successful rollback: manually pinning and starting the previous release remains a separate operator-approved operation. The staging activation ledger intentionally retains its original entry forever until a separately reviewed reconciliation design is implemented.
