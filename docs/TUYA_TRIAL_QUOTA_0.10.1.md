# OpenASICManager 0.10.1 — budget-safe Tuya Trial monitoring

## Evidence from operator's Tuya Cloud Usage screenshot (2026-12-02)

- Project: OpenASICManager; data center: Central Europe.
- Plan: **Cloud Develop Base Resource Trial**.
- Project-specific visible allowance: **30,000 API requests/month**.
- Message subscription monthly allowance: 140,000.
- Bound devices: 30 of 50 allowed.
- Usage displayed as 0, but **Data Update Time is 2026-11-30**,
  before the project creation timestamp of 2026-12-02. **Do not assume**
  API probes or future collector calls are free or uncounted.
- Tuya's generic Trial pricing documentation can differ (26,000 monthly
  requests). The operator's explicit project allowance takes priority;
  an added safety margin is warranted. Trial may be disallowed for
  commercial operation and does not permit overage. Check terms,
  expiration, and actual API usage before long-term operation.

## Chosen cadence and upper-bound planning

- Approximate calls per full farm scan: 1 auth token + 2 inventory pages
  + 29 per-device statuses + 1 distinct-model specification = **33**.
  API specifications/models or retry behavior may change this budget.
- Every 15 minutes (original 0.10.0 default): 33 * 4 * 24 * 31 =
  98,208 monthly — **not permitted for this Trial allowance**.
- Every 1 hour: 33 * 24 * 31 = 24,552 monthly — small buffer, and
  inconsistent with an account whose published generic Trial is 26k.
- **Every 2 hours**: 33 * 12 * 31 = **12,276 monthly** — about 41% of
  screenshot quota and under 26k reference allowance too.
- Actual consumption: consult Cloud → Data Statistics → API Statistics
  after the statistics update timestamp advances. Do not equate
  completed GET requests with billed quota count without validation.

## Change in 0.10.1

- Optional systemd timer changed to `OnCalendar=*-*-* 00/2:00:00`.
- Cache TTL supports 60..21600 seconds (previous maximum 3600).
- Existing default TTL of 1200 seconds is unchanged for installations
  not yet configured. **For this two-hour collector set
  `POWER_DEVICES_CACHE_MAX_AGE_SECONDS=10800`** in the protected
  `/etc/openasicmanager/openasicmanager.env`.
- Once three hours old, relays become UNKNOWN and power/current/voltage
  become unavailable rather than showing potentially stale ON/OFF.
- Controller remains disabled: no Tuya switch commands, no writes,
  no ASIC scheduler/monitor changes, no database migrations.
- Timer unit is NOT automatically installed or enabled by the
  transactional upgrader. Its manual installation and opt-in are
  **separate and subsequent** operations.

## Recommended acceptance before enabling timer

1. Confirm production v0.10.0 healthy and API read-only Power page
   accepted with 29 farm devices and `1.15` absent.
2. Upgrade v0.10.0 -> v0.10.1 transactionally with verified backup
   and rollback safety.
3. Set protected app cache TTL env setting to 10800; back up original
   file, restart only OpenASICManager and verify /health=ok.
4. Install versioned collector service and timer files from the
   repository source checkout's `deploy/systemd` directory, NOT the
   deployed `/opt/openasicmanager/deploy` (which is not copied).
5. Verify the effective timer has ONLY the two-hour OnCalendar and
   no 15-minute inherited schedules. Ensure credentials are root:root
   mode 0600; cache root:openasicmanager 0640.
6. Run a one-shot collector acceptance, then enable the timer.
7. Monitor `systemctl list-timers`, collector result, web API
   freshness, and real usage counts for 48 hours after statistics
   update. Stop the timer if unexpected request consumption occurs.
8. Operator retains the ability to disable the timer without
   stopping the web or ASIC scheduler:
   `systemctl disable --now openasicmanager-tuya-cache.timer`.

**Do not store Client ID, Client Secret, Device IDs, or tokens in
GitHub, chat, logs, CLI arguments or browser responses.**
