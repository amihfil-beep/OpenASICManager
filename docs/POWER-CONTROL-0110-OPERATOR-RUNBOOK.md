# OpenASICManager 0.11.0 — Safe staging and final acceptance

Candidate: `release/0.11.0-power-control-rc1` / consolidated PR #152.

**This candidate cannot perform physical electrical switching.** It is a read-only dashboard, operator-factor verification and denial-only worker. Production OpenASICManager 0.10.1 has not been changed.

## Verified deployment facts (2026-12-02)

- HTTPS: `asc.alvaruscapital.com:443`, Nginx Basic Auth with file `/etc/nginx/.htpasswd-asic`.
- Nginx overwrites `X-Remote-User` with `$remote_user`, and proxies to `127.0.0.1:8088`.
- Web process runs as `openasicmanager`, with `NoNewPrivileges=true`, `ProtectSystem=strict`, `ProtectHome=true` and `UMask=0077`.
- Nginx workers run as `www-data`.
- A direct localhost request can spoof `X-Remote-User`. The worker therefore independently verifies the operator's separate TOTP secret and does not treat the HTTP header or Linux UID as proof of electrical authorization.
- Real Tuya device ID mapping of breaker 1.1, actual downstream ASIC loads and physical recovery supervision remain unverified.

## Safe staging (no deployment or activation was performed by this PR)

The systemd worker unit is a template and has no `[Install]` section. It cannot automatically start during the web app build. It is intentionally limited to `AF_UNIX` and `PrivateNetwork=true`, so it cannot make Tuya Cloud requests.

After the candidate is installed through the existing OpenASICManager deployment process and after confirming the deployed source is the expected audited commit, the following commands prepare **denial-only** worker credentials:

```bash
getent passwd openasicmanager-power >/dev/null ||
  sudo useradd --system --no-create-home --shell /usr/sbin/nologin \
    --gid openasicmanager openasicmanager-power

sudo install -d -o openasicmanager-power -g openasicmanager -m 0700 \
  /etc/openasicmanager-power

sudo install -m 0644 -o root -g root \
  deploy/systemd/openasicmanager-power-deny.service \
  /etc/systemd/system/openasicmanager-power-deny.service

sudo systemctl daemon-reload
sudo nginx -t
```

**Do not run the staging commands against the live system until the release source, systemd unit and rollback path have been reviewed.** This section is a procedure, not a record of execution.

For independent operator second-factor enrollment, use an interactive root terminal on the server:

```bash
sudo python3 scripts/power-worker-enroll-asicadmin.py
```

The helper creates a random secret in `/etc/openasicmanager-power/operators.json` with private ownership/permissions and shows the one-time authenticator provisioning URI. Do not copy it to chat or tickets. Enrollment does not enable service startup or power switching.

Only after installed source and private state paths have been independently inspected is it appropriate to start the **deny-only** worker for staging tests:

```bash
sudo systemctl start openasicmanager-power-deny.service
sudo systemctl status openasicmanager-power-deny.service --no-pager
sudo ss -xlpn | grep '/run/openasicmanager-power/control.sock'
```

The web diagnostic flags are **OFF by default**:

```
POWER_WORKER_DENY_PROBE_ENABLED=false
POWER_WORKER_TOTP_PREVIEW_ENABLED=false
```

Enabling `POWER_WORKER_TOTP_PREVIEW_ENABLED` only permits the worker to verify and consume a code. The HTTP response is always 423, with `electrical_command_sent=false` and `control_enabled=false`. It is not a switch enable flag.

## Private physical inventory contract (still NO-GO)

Before future supervised testing, record each physically traced circuit in a
worker-private file `/etc/openasicmanager-power/circuits.json`. Its directory
must be owned by `openasicmanager-power` with mode 0700, the file owned by the
same user with mode 0600. The expected JSON object contains exactly
`schema: 1` and `circuits: []`. Each circuit entry must contain exactly:

- `label`: one breaker 1.1–1.30
- `tuya_device_id`: exact verified Tuya Cloud device identifier, never from browser data
- `switch_code`: exactly `switch`, subject to independent DP check
- `miner_ids`: nonempty list of actual OpenASICManager miner IDs on that circuit
- `recorded_by`, `recorded_at`: technician and UTC epoch of inventory recording
- `manual_recovery_ref`: physical panel/recovery procedure reference

Duplicate device identifiers, duplicate ASIC membership across circuits,
unmapped or incorrectly formatted entries are all rejected. A local
inventory record is **not** an independent physical attestation.
The mapping module deliberately returns `physical_verified=false`.
The worker returns `PHYSICAL_MAPPING_UNAVAILABLE` when no matching private
entry exists and `PHYSICAL_LINE_NOT_VERIFIED` even when an entry exists.
Both outcomes are HTTP 423 BLOCKED. The browser never sees device IDs.

Do not populate a real device ID or ASIC ID by guessing; obtain these by
physically tracing and documenting breaker 1.1 with the on-site operator.

## Acceptance targets

1. Baseline read-only `/power` and `/api/power/devices` unchanged.
2. Exactly one circuit `1.1` presents the ON/OFF **preview**; no bulk actions.
3. Preview and operator verification return only HTTP 423 BLOCKED, including when a valid TOTP is consumed.
4. Unknown/expired/reused TOTP and more than five guesses in five minutes do not verify.
5. The operator secret is never returned, logged, made available to `openasicmanager`, or stored in the user's browser beyond the request.
6. Only the Linux `openasicmanager` UID can connect to the Unix worker; even that UID cannot authorize power switching.
7. Every handled worker denial is durably logged before replying; log failure fails closed.
8. The dispatch ledger can record only `PREPARED`. `SEND_STARTED` and `RESULT_REPORTED` are structurally prohibited by the RC1 ledger.
9. No production module imports or constructs the live Tuya HTTPS sender. The network-isolated worker cannot send a cloud POST.
10. Deployment/restart does not interrupt monitoring or existing ASIC mining jobs.

## Physical GO/NO-GO conditions for later live operation

Until the following independently verifiable evidence exists, **NO-GO** for ON/OFF:

- Physical cabinet and precise breaker 1.1 mapping: Tuya device identifier, one Boolean switch function, and connected ASICs.
- On-site operator, safe power restoration procedure, maintenance window, and checks for active jobs and downstream loads. Current ASIC `control_jobs` treat `QUEUED` and `RUNNING` as active (`app/control/repository.py`), but the specific set of miners powered by breaker 1.1 is not yet known, so a safe nonempty per-breaker check cannot be implemented or accepted without physically verified mapping and a read-only worker-trusted data source.
- Immediate independent Tuya status/online read (not the cached monitoring snapshot).
- Separately reviewed real privileged execution service, worker-owned credential storage, pre-send immutable audit, one-attempt rule, crash recovery with `UNKNOWN` state, no automatic retries.
- Explicit hardware enablement, operator authorization for this action, and a supervised test/rollback.

Neither a green CI result nor a valid TOTP authorizes electricity control.

## Safe rollback

The deny-only worker does not need to be running for the existing read-only dashboard. For a staging rollback:

```bash
sudo systemctl stop openasicmanager-power-deny.service
sudo systemctl reset-failed openasicmanager-power-deny.service
```

Return web diagnostics to the default-off values, restore the previous deployment using the established production rollback procedure, and verify `/power` monitoring. Do **not** delete private audit files during rollback.
