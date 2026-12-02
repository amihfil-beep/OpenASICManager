# OpenASICManager 0.10.0 — Tuya Cloud snapshot + read-only Power UI

> **Update 2026-12-02:** Version 0.10.1 supersedes the optional 15-minute
> timer with a 2-hour cadence for the operator's 30k/month Tuya Trial
> allowance. Set cache TTL to 10800 seconds. See
> `docs/TUYA_TRIAL_QUOTA_0.10.1.md`. The 0.10.0 procedure below is
> retained as the historical implementation description; do not enable
> its 15-minute timer on this Trial account.

Status: **source-only implementation; not deployed to production 0.9.1**.
No electricity switching, no live relay commands, no ASIC scheduler or
monitoring integration, no database migrations. Operator acceptance required
before deploying the server feature.

## Validated actual Cloud scope, 2026-12-02

- Tuya Cloud data center: `central-europe`.
- Project inventory: 31 devices (20 + 11), with 0 status GET failures.
- Farm selection: exact `1.1` through `1.30` names only.
- Two devices at other locations are excluded BEFORE status polling:
  `Входная дверь алварус 23` and `BNS/SH-3/16A/WIFI`.
- Missing `1.15`: NOT found in linked project; never interpret as OFF.
- 29 farm devices report ONLINE and ON; zero W and zero A are acceptable
  readings and are **not** translated into alarms.
- Device-specific Tuya specification confirmed V scale 1, W scale 1,
  current unit mA scale 0; `add_ele` has scale 3 but unspecified unit,
  so this feature deliberately does NOT display cumulative kWh.

## Security / architecture

1. A separate **root-only one-shot collector** reads a credential JSON
   file at `/etc/openasicmanager/tuya-cloud.json`. File ownership root:root,
   mode 0600. It uses signed GET requests for project inventory, one
   status read for each of the 29 farm devices, and one specification per
   model. Never sends commands or writes to Tuya.
2. The collector constructs a strict **whitelist-only** snapshot:
   name, ONLINE or UNKNOWN, reported relay state, V/A/W when available,
   generated-at epoch, missing farm labels and counts. Device IDs,
   localKey, token, secrets, geographic data, device IPs, product IDs
   and command/functions are never serialized to the cache.
3. Snapshot is atomically saved to
   `/var/cache/openasicmanager/tuya-power.json` with ownership
   root:openasicmanager, mode 0640. Parent directory is root-owned,
   group openasicmanager, mode 0750. The regular web process runs under
   user openasicmanager and can ONLY read the sanitized snapshot.
4. The web app's existing GET `/api/power/devices` is optionally switched
   to this local cache by `POWER_DEVICES_CACHE_ENABLED=1`, provided
   `POWER_DEVICES_ENABLED=1`. Both default to false. HTTP requests never
   trigger Tuya Cloud access. Cloud JSON responses are no-store.
5. The reader rejects unexpected fields/secret-bearing cache objects,
   malicious symlinks, huge files, inconsistent device counts, duplicate
   names, nonfinite/out-of-range metrics, writable-by-world cache files.
6. If the cache is absent, the page reports "Нет кеша Tuya". If it is more
   than 1200 seconds old (or too far in the future), all cached ON/OFF
   states become UNKNOWN and all measurements become unavailable. The
   29 names remain visible and missing `1.15` remains a historical
   inventory observation, not an electrical status claim.
7. The UI shows Tuya's **reported** relay state, not independent
   evidence that contacts are closed or power is safe. ASIC PAUSE is
   never used as electrical switching authority. No POST or electricity
   control endpoint is created.

## Review and nonproduction acceptance

From the repository checkout (after pulling the approved main commit):

    cd /root/projects/openasicmanager
    PYTHONPATH=app /opt/openasicmanager/venv/bin/python -m unittest discover -s tests -p test_tuya_power_cache.py -v

Other main test suites and deployment smoke tests must remain green.

## Proposed manual deployment after separate operator approval

Do NOT run these steps until source acceptance, credentials isolation,
Nginx authentication and backup/rollback checks are complete.

After accepting the 0.10.0 release in GitHub, use the existing
transactional upgrader from the clean **source checkout** at
`/root/projects/openasicmanager`; it performs preflight, backup,
staging and rollback. The active application is under `/opt/openasicmanager`.
The upgrader copies `app/`, `scripts/`, the dependencies and `VERSION`
but does **not** copy the `deploy/` directory into the active tree.
Therefore the optional Tuya systemd units must be installed from the
versioned source checkout, **not** from `/opt/openasicmanager/deploy`.

Do not run the upgrade until preflight verifies the currently installed
version, backup storage, Nginx Basic Auth and normal health.
After successful transactional upgrade:

    sudo install -m 0644 /root/projects/openasicmanager/deploy/systemd/openasicmanager-tuya-cache.service /etc/systemd/system/openasicmanager-tuya-cache.service
    sudo install -m 0644 /root/projects/openasicmanager/deploy/systemd/openasicmanager-tuya-cache.timer /etc/systemd/system/openasicmanager-tuya-cache.timer
    sudo systemctl daemon-reload

These units remain **disabled**. Do not start the optional timer yet.

Create credentials interactively on the server without using shell history,
GitHub, chat, logs, command arguments, or plaintext output:

    sudo /opt/openasicmanager/venv/bin/python /opt/openasicmanager/scripts/tuya-cloud-cache-update --configure

The script prompts for data center (`central-europe`), Client ID and Secret,
hides credential inputs, and writes 0600 root-only file; it does not overwrite
existing credentials. Do not copy client secrets to environment variables.

Perform the one-shot real-cloud collector validation (no electrical commands):

    sudo systemctl start openasicmanager-tuya-cache.service
    sudo systemctl show -p Result -p ExecMainStatus openasicmanager-tuya-cache.service
    sudo stat -c '%a %U:%G %n' /etc/openasicmanager/tuya-cloud.json /var/cache/openasicmanager /var/cache/openasicmanager/tuya-power.json

A oneshot service may display `inactive` after a successful exit. Verify its
last result using `systemctl show -p Result -p ExecMainStatus` and recent
journal lines. Expected cache ownership: 640 root:openasicmanager. Check that
no private fields are present, without printing the secret config.

Only after verifying source, file permissions, Nginx Basic Auth and cache
freshness, set the following values in the existing protected application
environment and restart the web application in a reviewed change window:

    POWER_DEVICES_ENABLED=1
    POWER_DEVICES_CACHE_ENABLED=1
    POWER_DEVICES_CACHE_PATH=/var/cache/openasicmanager/tuya-power.json
    POWER_DEVICES_CACHE_MAX_AGE_SECONDS=1200

Then inspect `/power` and `/api/power/devices` and confirm only 29 farm
devices, missing 1.15, zero 0.0 W preserved, and all controls absent.
Enable the optional timer only *after* deciding whether one scan per 15
minutes complies with the actual Tuya project API entitlement:

    sudo systemctl enable --now openasicmanager-tuya-cache.timer

A single update consumes approximately one token request, two inventory
requests, 29 status requests and a small number of product specification
requests. The collector uses 150 ms pacing, no retries, and does not
interact with the OpenASICManager miner polling or control queues.
Do not enable periodic checks until Tuya Cloud quota and account cost
limits are understood. Some data can be cached by Tuya.

## Rollback

Turn off `POWER_DEVICES_CACHE_ENABLED` and/or
`POWER_DEVICES_ENABLED` in the protected application environment, and
restart only the web service according to the agreed release procedure.
Disable the optional timer:

    sudo systemctl disable --now openasicmanager-tuya-cache.timer

Rollback does not send any electrical commands and does not affect ASIC
schedules. Do not delete the existing credentials or cache automatically,
so an operator can deliberately perform secret rotation or cleanup.
