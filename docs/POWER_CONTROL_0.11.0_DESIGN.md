# OpenASICManager 0.11.0 — staged power control, safety and first breaker acceptance

Status: **READ-ONLY readiness prototype in GitHub; NO electrical switching
implementation, production changes, or web buttons**. This document
describes future authorisation requirements; it does not authorise power use.

## Site facts accepted 2026-12-02

- Production `0.10.1` runs safely with Tuya READ-ONLY /power dashboard.
- Tuya account region Central Europe; trial 30,000 calls/month; refresh every
  2 hours and cache valid 3 hours.
- Project inventory presently 30 devices; 29 farm labels `1.1..1.30`
  except **`1.15`**, plus one unrelated object. Inventory count may vary.
- Current Cloud relay ON/OFF is a reported logical DP, NOT independent proof
  of the physical electrical contact state.
- The numbering is a Smart Life label. There is NO accepted physical wiring
  map proving breaker 1.N controls a particular ASIC, PDU or safe test load.
- Current `ReadOnlyTuyaCloud` intentionally sends GET only.
- An electrical OFF action could abruptly power down several ASICs, damage
  equipment/data or affect unrelated power loads if mapping is wrong.

## Tuya API evidence

Tuya's 2026-06-16 documentation specifies:
- `GET /v1.0/iot-03/devices/{device_id}/functions` to discover a device's
  available command codes, types and parameter constraints.
- `POST /v1.0/iot-03/devices/{device_id}/commands` to issue commands.
  Do not assume a generic `switch`, `switch_1`, or `switch_led` from
  device category or name; the actual one-device function schema must
  be checked first.
- API returning `result:true` may indicate command accepted, **not**
  independently established physical relay movement; independent
  verification is necessary for critical power systems.

## Stage A — safe, live, one-device GET-only readiness (implemented)

Run the read-only CLI from approved source checkout:

    cd /root/projects/openasicmanager
    PYTHONDONTWRITEBYTECODE=1 /opt/openasicmanager/venv/bin/python scripts/tuya-power-control-probe --device 1.1

This command requires root, reads existing root:root mode 0600 Tuya secrets,
gets token, paginates inventory, strictly selects one exact farm label
`1.1..1.30` (never excluded external devices), and reads this device's
single /status and /functions. It prints only the name, last reported
relay ON/OFF, capability Boolean switch YES/NO, inventory counts,
and explicitly marks physical mapping NOT VERIFIED/control NOT ARMED.

**It never contacts /commands, does not alter a relay, create a database
record, change the cache, or restart the web application.** Running from
the source checkout does not deploy or activate 0.11.0 in production.
The sample label 1.1 is only for GET-only metadata exploration, NOT a
chosen or approved candidate for a future real power-off test.

If the command function is not exactly `code=switch,type=Boolean` with
a unique Boolean status DP `code=switch`, mark readiness BLOCKED,
do not guess a function code. If the device is missing/offline or names
are duplicates, stop without any action.

## Stage A.2 — offline Tuya switching protocol groundwork (implemented)

The real `1.1` operator probe on 2026-12-02 returned:
`ONLINE`, `switch status=ON`, `Boolean switch command declared=YES`,
`physical_mapping_verified=NO`, and `electrical_command_sent=NO`.

The pure `app/power_devices/control_protocol.py` module prepares the exact
single command JSON bytes and the documented POST HMAC-SHA256 signature
with `SHA256(body_bytes)` and the fixed Tuya command endpoint. It explicitly
rejects arbitrary device IDs/URLs, multi-command bodies, malformed
timestamps/nonces and non-Boolean values. It **does not perform HTTP POST,
does not read installed Cloud credentials, and cannot switch a device**.
Its unit tests use only synthetic identifiers and secrets.

Tuya's documentation specifies:
- POST `/v1.0/iot-03/devices/{device_id}/commands`;
- body `{"commands":[{"code":"switch","value":false}]}` is valid only
  once the actual selected device specifically declares `switch:Boolean`;
- signed request body must use the exact bytes transmitted, not the
  empty-body GET hash;
- an API acceptance result is not proof of electrical contact state.

Test safely from the source checkout:

    cd /root/projects/openasicmanager
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=app /opt/openasicmanager/venv/bin/python -m unittest -v tests.test_tuya_switch_protocol

Running those tests cannot send commands: there is **no network client,
web control route or executor** in the module.

## Stage A.3 — fail-closed safety gate and private audit (implemented)

The *offline-only* `control_safety.py` module reviews an explicit intent for
one exact farm label. It checks actor identity, reverse proxy trust, verified
administrator role, physical wiring mapping, on-site recovery, active
maintenance window, device ONLINE, uniquely declared Boolean switch
function, no ASIC control jobs, downstream safe-to-switch assurance,
**authenticated live state no older than 30 seconds**, the target state
being different from the observed state, and an exact action-bound
confirmation phrase.

Even when all synthetic requirements are met, the result is
`REVIEW_ONLY`, **not** dispatch permission. No external API or worker calls
exist in this module. The 2-hour dashboard cache / 3-hour TTL is
**not** adequate evidence for an electrical command.

The separate `control_audit.py` uses its own SQLite ledger outside the
existing ASIC action_log and requires a private owner-only directory,
mode-0600 non-symlink database and a durable commit. Records include an
action, sanitized reason codes, fixed circuit label, actor and SHA-256
of an intent ID. They never include Tuya Device ID or secret.
Duplicate IDs fail (replay). SQLite triggers reject UPDATE/DELETE of
committed entries; this is protection against accidental modification,
not a substitute for off-host backups or privileged host protection.
Journal errors **deny** further progress; the
existing ASIC audit logger's best-effort behavior is deliberately NOT used
for electricity control.

Safe offline demonstration (one explicit label, no live control):

    cd /root/projects/openasicmanager
    PYTHONDONTWRITEBYTECODE=1 /opt/openasicmanager/venv/bin/python scripts/tuya-power-control-policy-preview --device 1.1 --action off

The program reads only the existing sanitized cache, then writes a
BLOCKED preview record in the separate root-only directory
`/var/lib/openasicmanager-power-control`. It never authenticates to Tuya,
does not call POST, and cannot switch a circuit. The explicit local actor
cannot satisfy web administrator verification. Its output is sanitized.

Automated tests:

    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=app /opt/openasicmanager/venv/bin/python -m unittest -v tests.test_tuya_power_control_policy_audit

IMPORTANT: These new files are **source-only**; no production environment
flags, API routes, web UI, systemd units, or command execution were
introduced. Stage B is still mandatory.

## Stage B — physical and administrative acceptance (REQUIRED)

Before enabling even one real relay toggle, obtain and document:
1. One specific operator-selected Smart Life label (no default target
   for destructive commands) and its identity verified against a
   physical breaker label / local installation.
2. Actual downstream consumers (ASIC IDs, PDUs, switches, network,
   essential equipment), electrical rating and a local test procedure.
   **Never assume numeric mappings** such as label 1.1 maps to ASIC 1,
   or IPs ascending between miner and breaker subnets.
3. An agreed maintenance window and a responsible person on-site able
   to isolate/recover the equipment if Cloud reports success but
   hardware disagrees; no test while active hashing or unsafe loads.
4. Production reverse-proxy authentication: verify actual Nginx Basic
   authentication and consistent `X-Remote-User` overwrite. Merely
   receiving a header in FastAPI is NOT administrative authentication,
   because requests can spoof headers if Nginx is not configured.
5. Formal administrator allowlist and separate protection for control
   endpoints, per-request CSRF defence and Origin/Host verification,
   short-lived one-time confirmation bound to actor, device, action
   and last known Cloud reading; never perform a command on GET.
6. Persistent audit **before** dispatch with actor, timestamp, target
   label, action, idempotency key and result. If audit cannot be saved,
   **deny** the command rather than attempting an unlogged action.
7. A root-owned, uniquely authorised single-command worker that reads
   private Tuya credentials, validates the selected Cloud device ID,
   its current signed GET state, and exact Boolean function schema,
   enforcing one-device allowlist, cooldown and no bulk controls.
   The web process must never read Tuya credentials or execute root
   commands; do NOT add an unauthenticated write endpoint.
8. No blind retries after ambiguous network/time-out failures:
   first query state, record UNKNOWN when uncertain, and require
   fresh human review before another electrical command.
9. Verify both Tuya-reported postcommand status and actual downstream
   electrical response. API `success=true` alone cannot assert physical
   disconnection/energization.

## Stage C — limited controls only after acceptance

One chosen breaker only, one command at a time, two-stage UX
with explicit acknowledgement that OFF physically removes power.
Automatic ASIC PAUSE/RESUME must not be coupled to an electrical command.
No bulk actions, auto-reconnect, hidden retries, or arbitrary Device ID
from HTTP. Root secrets and Cloud device IDs never appear in browser
responses or JavaScript; only a server-side allowlisted name is used.

## Rollback and current operational guarantee

Until separately reviewed and explicitly deployed, production continues
on v0.10.1 with existing GET-only telemetry, 2h refresh timer and 3h TTL.
No service unit, feature flag, web route or DB schema for electrical
control has been activated by this prototype PR.
