# M4c — signed, versioned module installation (pre-activation)

This package adds `module_sdk.installer.install_signed_snapshot` as a **non-executing** installation primitive. It deliberately does not enable Power, register a systemd service, or change the web router.

## Installation guarantees

1. Privileged caller only; installer root directory must be owned by the trusted local account and mode 0700.
2. Copy the source ZIP into a private snapshot, bounded to 16 MiB, fsync it, then revalidate the existing Ed25519 detached package signature against the trusted-publisher allowlist.
3. Reinspect the exact snapshot with the existing archive validator (no symlinks, path traversal, special entries, zip bombs, or duplicate entries).
4. Extract to a private scratch tree with bounded expanded bytes. No shell, subprocess or package hooks.
5. Produce `.oam-install-evidence.json` with package SHA256, module identity, version, publisher and per-file SHA256 hashes.
6. Make extracted files read-only, without executable bits, and publish by an atomic same-filesystem rename into `<root>/<slug>/<package-sha256>`.
7. Fail closed if that version is already present. Do not automatically activate or replace any running service.

## Required next steps before activation

- Pin `ExecStart` to an independently reviewed, hashed entrypoint in the installed version, rather than a mutable symlink.
- Establish dedicated service UID, the sandboxed systemd unit, and read-only access for that service.
- Add an installer-level audit record, safe version-selection transaction, and explicit rollback. Handle host-crash recovery.
- Validate a fully authenticated Core↔module gateway and `DISABLING` fencing/drain.
- Perform staging acceptance with fake circuits; maintain Tuya dry-run refusal until explicit operational approval.

**Production remains at 0.11.2. No live Tuya commands or migration are included.**
