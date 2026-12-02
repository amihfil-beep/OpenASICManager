# Smart Life / Tuya Cloud — read-only inventory acceptance

## Validated operator-supplied device specification (2026-12-02)

Single-device Tuya Cloud in **central-europe** responds to the GET status and
GET specification APIs. The actual device reports:
- \`switch\` boolean, true = Tuya-reported relay ON (not electrical contact proof).
- \`cur_voltage\` integer 2398, scale 1, unit V = 239.8 V.
- \`cur_current\` integer 42, scale 0, unit mA = 0.042 A.
- \`cur_power\` integer 55, scale 1, unit W = 5.5 W.
- \`countdown_1\` integer 0 seconds.
- \`fault\` bitmap 0; this is not a verified electrical safety status.
- \`child_lock\` boolean false.
- \`add_ele\` scale 3, but **no unit** was provided: do NOT call it cumulative energy or lifetime kWh. This client intentionally displays no energy_kwh.
- Various calibration coefs and string/enum settings appear in the raw cloud response but are not needed for read-only telemetry.

## Developer project discovery API

Tuya's officially documented \`GET /v2.0/cloud/thing/device?page_size=20\`
retrieves devices linked to the **cloud project**, with optional \`last_id\` for the
next page. The response includes a private **localKey**, as well as uuid,
location and other data. **Never print the raw response.** Our code explicitly
whitelists only display name, cloud online flag, product group, category and
an in-memory device ID used for subsequent authenticated GET calls.

The status API \`GET /v1.0/iot-03/devices/status?device_ids=...\` accepts up to
20 device IDs. Thirty cloud devices require at least two batches. To ensure
correct electrical units, query \`GET /v1.0/iot-03/devices/{device_id}/specification\`
on one representative of each distinct product. If specification fails, display
UNKNOWN, not an assumed scale. If an endpoint is unlicensed or permission-denied,
check Tuya Cloud Project → Cloud Services authorization and entitlements.

Sources:
- https://developer.tuya.com/en/docs/cloud/734e8088a6?id=Kcspwthd1f5tb
- https://developer.tuya.com/en/docs/cloud/2faa3c9f3d?id=Kconf3gjbtziq
- https://developer.tuya.com/en/docs/cloud/1ef1a3044b?id=Kconf2usgnfwo

## Real cloud batch endpoint rejection and conservative workaround

Operator acceptance on 2026-12-02:

- central-europe token request: PASSED.
- GET /v2.0/cloud/thing/device?page_size=20: PASSED (20 records).
- Next page with last_id: PASSED (11 records).
- Multi-ID bulk status GET: FAILED with Tuya 1004 (sign invalid),
  both with URI-encoded and literal comma query separators.
- Single-device GET /v1.0/iot-03/devices/{device_id}/status:
  PASSED previously, returning real breaker electrical data.

The underlying cause of the multi-ID signature failure is unconfirmed.
The next CLI acceptance does not use this endpoint. Instead it obtains
one token, pages the authorized project inventory and calls the proven
per-device status GET, at most 64 devices, with 150 ms pacing and no retry.
One device-specific failure is shown as STATUS UNAVAILABLE, not OFF.
Signing/token failures stop immediately. Product-specific specifications
are requested with the same token.

This is a one-shot diagnostic, not a scheduled poller. Individual reads
consume more Cloud API quota than batches. Do not enable periodic
polling until account limits and integration caching are established.

The previous bulk library method remains experimental and unused by the CLI.

## First isolated acceptance

Source code test only. Does not deploy to or restart production version 0.9.1.

    cd /root/projects/openasicmanager
    git switch main
    git pull --ff-only origin main
    PYTHONDONTWRITEBYTECODE=1 /opt/openasicmanager/venv/bin/python scripts/tuya-cloud-inventory-check

Data center: \`central-europe\` (confirmed for this Smart Life account).
Enter project Client ID and Client Secret privately via masked terminal prompts.
**Do not place them in command arguments, screenshots, issue tracker, shell
history or chat.** Do not transmit any Local Keys.

Output: number of authorized cloud project devices, count with candidate
breaker status DPs, sanitized user-defined names, Cloud ONLINE/OFFLINE,
relay **reported** status, V/A/W when a matching product specification is
available. No Device IDs, UUIDs, Local Keys, tokens, geolocation, source IP
addresses, or private text fields are shown. The API might expose cached
last reported relay state; cloud online is separately checked. UNKNOWN cannot
be equated with breaker OFF. Code never performs any POST or electrical command.

The requested 30 devices may not be the only devices linked to the project.
The check does not automatically add all devices to the production power
catalog; review the output and mappings separately before deployment.

No SQLite changes, no systemd changes, no production restarts, no device
switching. Source-only feature branch merged after tests and CI.


## Farm-only acceptance: other locations excluded (2026-12-02)

Live acceptance after PR #132 corrected canonical sorted pagination:
- Tuya Cloud project inventory: 31 devices (2 pages: 20 + 11).
- GET status failures: 0. Read-only electrical telemetry verified.
- Operator designated two project devices as **other locations**:
  `Входная дверь алварус 23` and `BNS/SH-3/16A/WIFI`.
- The farm has exactly **29 listed devices**, named `1.1` through `1.30`,
  except **`1.15` which is absent**. The previously reported `30` breaker
  candidates included the external door; that count is NOT the farm count.
- Never infer that absent `1.15` is OFF or disconnected; it is simply
  absent from currently authorized project inventory.

The CLI `scripts/tuya-cloud-inventory-check` now calls the dedicated
`read_farm_power_snapshot()` and filters **before** reading status or
specification: only exact normalized names `1.1` ... `1.30` are permitted.
Other project devices are discovered as metadata (needed for pagination),
but never requested for status/specification and never shown as farm cards.
Cloud response order is irrelevant; farm rows are sorted numerically.
Duplicate farm names are rejected rather than conflating independent devices.
Output reports project total, excluded count, found/30 and missing labels.

Selection by Smart Life display name is a temporary operator-approved
boundary, not a physical wiring certificate. Never assume that names
`1.1` to `1.30` map to IPs `.31` to `.60` or miners in ascending order.
Production power page still shows its original disabled/local inventory
until a separate secure credential/cache/deployment acceptance is completed.
## Next steps

After count and cloud permission validation, design secure, minimal
server-side credentials and device ID storage with 0600 permissions and
appropriate service access, rate-limited polling, cache timestamps, stale data
handling and optional associations to named ASICs. Then release v0.10.0 via
tested transactional deployment. Never associate \`192.168.1.31\` with \`1.1\`
just because their numbers appear in sequence: exact MAC/DHCP mapping is
needed for a trustworthy association.
