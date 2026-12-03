# Changelog

All notable changes to OpenASICManager will be documented in this file.

## [Unreleased]

## [0.11.0] - 2026-12-03

Power Control preview and safety foundation (**physical switching deliberately disabled**).

- Add operator-visible circuit 1.1 ON/OFF *preview*; API always refuses
  electrical operation with HTTP 423 and `electrical_command_sent=false`.
- Introduce offline-only one-action approval, hardened worker TOTP,
  tamper-resistant-in-practice denial logs, one-use scoped nonce ledger,
  immutable PREPARED-only dispatch journal, SY1 telemetry and readback
  validation, and exact ASIC-to-circuit diagnostic mapping.
- Verified test mapping: Tuya breaker 1.1 powers ASIC-081
  (192.168.1.81, internal miner ID 5), cloud status GET online.
- Real Tuya POST adapter exists only as isolated, unwired source code.
  No release service or API endpoint can send ON/OFF.
- No power-worker autostart, no automatic switching, no new DB migration;
  normal ASIC monitoring, scheduling, miner actions and Tuya GET cache
  continue unchanged.
- Intended upgrade: transactional `openasicmanager-upgrade` from v0.10.1,
  with online backup, health checks and automatic rollback on failure.
- Enabling live electricity control requires a separate reviewed change,
  supervised testing and independently validated operator approval.


- Begin offline-only v0.11.0 electricity-control safety policy and root-private
  append-only-in-practice SQLite review journal. Reject missing physical
  mapping/admin trust, stale cloud state, concurrent ASIC jobs and absent
  explicit confirmation; anti-replay request identifiers. Fail closed if
  audit is inaccessible. Optional local CLI writes a DENIED preview record;
  it cannot reach Tuya or switch relays. Production v0.10.1 is unchanged.

- Begin 0.11.0 Power Control preparation with **GET-only** single-farm-breaker
  `/functions` + `/status` capability verification. No POST/control endpoint,
  release version change, UI buttons or physical relay switching in this step.
  Physical mapping, admin authentication, durable audit and single-command
  worker require separate acceptance before any actual ON/OFF commands.

## [0.10.1] - 2026-12-02

Tuya Cloud Trial Edition API-budget safety patch.

- Change optional collector timer from 15 minutes to every 2 hours.
- Allow configured Power cache lifetime up to 6 hours; use 3 hours for
  the 2-hour collector cadence so normal timer jitter does not cause
  intermittent UNKNOWN states. Default TTL stays 20 minutes until
  explicitly configured.
- Approximate consumption at 33 calls per scan: 12,276 calls in a
  31-day month versus the account's screenshot allowance of 30,000.
- API usage shown as zero on 2026-12-02 was marked as updated on
  2026-11-30; it is not evidence that live probes cost zero calls.
- Trial resource packs may restrict commercial usage and overages;
  verify actual allowance/expiry before treating it as permanent.
- Existing ASIC scheduler, monitoring, PAUSE/RESUME and read-only
  relay-control policy are unchanged.


## [0.10.0] - 2026-12-02

Tuya Smart Life read-only power integration (opt-in) and reliability groundwork.

### Added

- New separate `/power` dashboard and `/api/power/devices` read-only route,
  both disabled by default.
- Tuya Cloud signed GET status and device specification reads with
  model-specific V/A/W scaling. Remote relay ON/OFF is reported state,
  not proof of electrical contact position.
- Farm-only device scope for numbered circuits `1.1` through `1.30`,
  excluding two unrelated devices in the same Tuya Cloud project.
  Missing `1.15` remains absent/unknown, never synthesized as OFF.
- Root-only interactive Tuya credentials, group-readable sanitized cache,
  optional root-run 15-minute collector service and timer (not enabled
  automatically), and safe stale-data handling.
- Separate optional network connectivity watchdog for production health
  visibility (not enabled by this release).

### Fixed

- Canonical alphabetical Tuya Cloud inventory pagination query order.
- Cloud inventory GET signing issue exposed by real 31-device operator
  acceptance. The bulk status query is not used by the farm collector.
- Sensitive Tuya device identifiers, local keys and API tokens are never
  published by the Power UI or snapshot cache.
- Zero watt/current readings remain valid and do not imply relay OFF.

### Rollout and safety

- Upgrade from 0.9.1 through the existing transactional upgrader with
  verified backup, /health postflight and automatic rollback.
- The Tuya feature flags remain disabled by default. Separate root
  credential configuration, one-shot cache acceptance and Nginx
  authentication checks are required before enabling the power page.
- A 15-minute cloud refresh timer is opt-in and must not be enabled until
  Tuya API usage/quota and costs are reviewed.
- No Tuya relay ON/OFF commands, automatic breaker toggling, miner
  PAUSE/RESUME changes or breaker-to-ASIC physical mapping are introduced.
- No Power-related database migration.


## [0.8.2] - 2026-10-22

Upgrade reliability hotfix.

### Fixed

- Start Uvicorn through `/opt/openasicmanager/venv/bin/python -m uvicorn`.
- Prevent staged upgrades from failing with systemd `203/EXEC` after the prepared application tree is moved into place.
- Add regression coverage for the production systemd runtime entrypoint.

### Compatibility

- `VERSION` and runtime `APP_VERSION` are aligned at `0.8.2`.
- Version 0.8.2 supersedes 0.8.1 as the recommended upgrade target.
- Existing transactional health checks and rollback behavior remain unchanged.

## [0.8.1] - 2026-10-22

Dashboard usability update.

### Added

- Drag-resizable columns for the main ASIC inventory table.
- Browser-local persistence of selected column widths.
- Synchronized horizontal scrolling above and below the main ASIC table.
- `RESET COLUMNS` control and minimum column widths.
- Regression coverage for the resizable table layout.

### Compatibility

- No scheduler, API, database or ASIC-control semantics are changed.

## [0.8.0] - 2026-10-21

Per-ASIC physical service-history release and clean-deployment hardening.

### Added

- Persistent physical service history linked to `miner_id`.
- Per-miner service-history create/list API.
- Service work-type validation and `OTHER` category.
- Per-record performed time, description, part/serial information, performer and audit metadata.
- Latest-service summary in the fleet status model.
- Service History workflow in the dashboard.
- Regression coverage for miner linkage, validation, missing miners and control-job isolation.

### Fixed

- Repair malformed installer shell test expressions found during clean Ubuntu 24.04 deployment.
- Correct Remote Web synchronization systemd sandbox access required by nginx runtime/log paths.
- Allow Remote Web synchronization to access the live SQLite WAL database.
- Preserve the established `m<last-octet>.<base-domain>` Remote Web hostname format.

### Safety and compatibility

- Service-history writes never queue PAUSE, RESUME or REBOOT.
- Service history does not alter scheduler state, manual overrides, anomaly state or Planned Maintenance.
- Service history and Planned Maintenance remain separate concepts.

## [0.7.0] - 2026-09-25

Group-aware scheduler release focused on deterministic per-miner scheduling, explicit FARM and GROUP rule scopes, safe server-derived rule preview and clear effective scheduling visibility while preserving the existing verified per-miner control pipeline.

### Added

- Explicit FARM and GROUP scopes for scheduler rules.
- Operational-group selection in the scheduler rule editor using the existing fleet-group model.
- Current group-member counts and visible dynamic-membership semantics for GROUP scheduling.
- Server-derived scheduler-rule preview before saving or enabling a rule.
- Preview details for scope, target group, action, days/time, current affected schedulable ASIC count, next run and conflicting rules.
- Effective per-miner scheduler context in the status/dashboard read model, including source scope, source group, effective rule/action and next applicable transition.
- Dashboard visibility for FARM/GROUP scope in the scheduler rules table.
- Regression coverage for scoped conflicts, effective per-miner schedules, preview semantics and dashboard integration.

### Changed

- Scheduler evaluation now resolves applicable rules per miner instead of relying on one farm-wide effective result.
- GROUP rules take precedence over FARM rules for miners that currently belong to the targeted operational group.
- Ungrouped miners continue to follow applicable FARM rules only.
- GROUP scheduling follows current group membership dynamically; moving a miner into or out of a group changes future applicability without issuing an immediate ASIC command.
- Manual scheduler overrides now expire at the next transition applicable to the individual miner rather than one global farm transition.
- Conflict detection is scope-aware so unrelated GROUP rules may coexist while overlapping rules for the same effective scope are rejected.
- The dashboard requires a current server-approved preview of the exact rule configuration before saving it.
- Enabling an existing disabled rule now performs the same server-side preview and conflict validation first.
- Per-miner scheduler visibility no longer fabricates one global next transition when effective schedules differ between miners or groups.

### Safety and compatibility

- Existing installations upgrade existing scheduler rules as FARM-scoped rules, preserving previous behavior by default.
- Existing per-miner `schedule_enabled` remains authoritative.
- The global scheduler ON/OFF setting remains the top-level scheduler kill switch.
- Scheduler actions remain PAUSE and RESUME only; scheduled REBOOT is not introduced.
- Preview is read-only and never queues ASIC control jobs.
- Saving or enabling a rule does not bypass normal scheduler evaluation or the existing verified per-miner control queue.
- Invalid or deleted GROUP references are rejected rather than silently broadened to FARM scope.
- Group membership changes by themselves never issue PAUSE, RESUME or REBOOT commands.
- One miner's control or verification failure does not rewrite another miner's scheduler result.
- Maintenance, anomaly detection and notification policy remain separate from scheduler decision-making.
- Public transactional upgrades remain supported from OpenASICManager 0.2.0 and newer public releases.
- Historical private/legacy 1.5.2 deployments remain outside the generic public upgrade contract.

## [0.6.0] - 2026-09-25

Fleet-groups and bulk-operations release focused on operating a real ASIC fleet as deterministic operational groups while preserving the existing per-miner verification, anomaly, maintenance and audit safety boundaries.

### Added

- Persistent named operational miner groups with zero-or-one group membership per miner.
- Group management API and dashboard workflows for creating, renaming, deleting, assigning, moving and clearing membership.
- Group-aware inventory filtering and group context in fleet views.
- Group-level anomaly-policy overrides with deterministic `GLOBAL -> GROUP -> MINER` inheritance.
- Per-field anomaly-policy source visibility for GLOBAL, GROUP and MINER values.
- Group-scoped planned maintenance with immutable membership snapshots captured when the window is created.
- Group-aware maintenance and issue views, including snapshot counts, current issue-group context and group filters.
- Safe bounded bulk PAUSE, RESUME and REBOOT for explicitly selected miners or one operational group.
- Server-side bulk eligibility preview with explicit per-target accepted/rejected results.
- Bulk-operation progress through the existing per-miner control-job read model.
- Stronger typed confirmation for bulk REBOOT.
- Permanent regression coverage for group membership, layered anomaly inheritance, snapshot maintenance and bulk-control safety semantics.

### Changed

- Anomaly-policy inheritance now resolves applicable fields in deterministic order: GLOBAL, then GROUP, then MINER.
- The shared anomaly scan interval remains global-only and cannot be overridden at group or miner level.
- Moving or ungrouping a miner is rejected when the resulting inherited anomaly policy would be invalid.
- Deleting a group ungroups current members without deleting miners, telemetry, incidents or historical maintenance snapshots.
- GROUP maintenance coverage follows the creation-time snapshot rather than later group membership changes.
- Group rename or deletion does not rewrite the identity or membership of an existing maintenance snapshot.
- Safe bulk control fans accepted targets into the existing verified per-miner control-job pipeline rather than creating a second control engine.
- Each accepted bulk target retains its own job, verification lifecycle, manual-override behavior and audit history.
- Unsupported, disabled, missing or already-busy bulk targets are reported explicitly instead of being silently skipped.

### Safety and compatibility

- Existing installations upgrade with all pre-existing miners initially ungrouped.
- Ungrouped miners retain the previous global/per-miner anomaly behavior unless an operator explicitly assigns a group.
- Existing per-miner anomaly overrides remain supported and take precedence over group values.
- Existing FARM and MINER maintenance windows remain supported.
- GROUP maintenance affects anomaly suppression only; it never automatically PAUSEs, RESUMEs or REBOOTs ASICs.
- Group membership changes alone never issue ASIC-control commands.
- Bulk control requires explicit operator selection and submission.
- The new bounded bulk API has no ALL or wildcard selector and limits one request to 50 ASICs.
- Bulk REBOOT requires explicit confirmation in both the dashboard workflow and backend request.
- Bulk control does not add a bulk job table, bulk worker or alternate control state machine.
- The existing verified per-miner worker remains the execution authority for PAUSE, RESUME and REBOOT.
- Existing scheduler/manual-override semantics are preserved for bulk actions exactly as for equivalent individual actions.
- Public transactional upgrades remain supported from OpenASICManager 0.2.0 and newer public releases.
- Historical private/legacy 1.5.2 deployments remain outside the generic public upgrade contract.

## [0.5.0] - 2026-09-24

Incident-workflow and fleet-policy release focused on giving operators explicit control over issue acknowledgement, planned maintenance, miner-specific anomaly policy exceptions and Telegram incident delivery while preserving separation between detection, history, notifications and ASIC control.

### Added

- Operator acknowledgement workflow for anomaly issues, including acknowledgement actor, timestamp and optional bounded operator note.
- Dashboard and API support for acknowledging and clearing acknowledgement without changing automatic anomaly open/resolve behavior.
- Time-bounded maintenance windows with farm-wide or per-miner scope.
- Maintenance scheduling, extension and explicit early termination from the dashboard/API.
- Planned-maintenance suppression for new covered anomaly incidents while telemetry and audit history continue normally.
- Per-miner anomaly policy overrides with global inheritance as the default.
- Per-field GLOBAL / OVERRIDE source visibility and effective anomaly policy in the API/dashboard.
- Explicit set, update, clear and inherit-all workflows for per-miner anomaly policy.
- Persistent Telegram incident-delivery policy with independent controls for new issues, recovery/clear, acknowledgement, control failures and maintenance events.
- Telegram Incident Policy dashboard controls and secret-safe read/update API.
- Audit coverage for acknowledgement, maintenance, anomaly-policy override and notification-policy changes.
- Regression coverage for issue lifecycle, maintenance expiry/scope, policy inheritance, notification routing and delivery/history separation.

### Changed

- Anomaly issues now distinguish automatic condition state from operator acknowledgement state.
- Maintenance is evaluated independently from scheduler/control state and never acts as an ASIC control command.
- Still-active anomaly conditions become eligible for normal handling again after maintenance expires.
- Selected miners may use explicit anomaly grace/threshold overrides while all unset fields continue following the global policy.
- Global anomaly scan interval remains global-only because it controls the shared scan loop.
- Global anomaly-policy updates are rejected when they would make an existing valid per-miner effective policy invalid.
- Telegram incident routing is now policy-controlled after audit persistence instead of being tied only to a fixed event list.
- Farm-summary scheduling and delivery remain independent from incident notification policy.

### Safety and compatibility

- Acknowledgement means “seen by an operator”; it does not mark an underlying anomaly as fixed.
- Acknowledgement, maintenance and anomaly-policy configuration never automatically PAUSE, RESUME or REBOOT an ASIC.
- Maintenance windows are explicitly bounded and do not stop telemetry collection or erase issue/audit history.
- Existing miners without per-miner overrides retain the 0.4.0 global anomaly behavior.
- Per-miner overrides affect anomaly evaluation only and do not directly control ASICs.
- Existing Telegram incident behavior remains compatible by default: issue-open, issue-resolved and control-failure delivery remain enabled when Telegram itself is enabled.
- Newly introduced acknowledgement and maintenance Telegram event classes are opt-in by default.
- Telegram remains globally disabled by default on fresh installations.
- Disabling a Telegram delivery class does not prevent issue persistence or audit logging.
- Telegram policy read models and audit events do not expose bot tokens, chat IDs or proxy secrets.
- Existing farm-summary configuration remains independent and unchanged.
- Public transactional upgrades remain supported from OpenASICManager 0.2.0 and newer public releases.
- Historical private/legacy 1.5.2 deployments remain outside the generic public upgrade contract.

## [0.4.0] - 2026-09-17

Farm-observability and policy release focused on making a small real-world ASIC farm easier to observe, diagnose and configure from the dashboard while preserving the operational-safety foundation introduced in 0.3.0.

### Added

- Configurable global anomaly policy for scan interval, offline grace, overheat trigger/clear thresholds, overheat grace and scheduler-mismatch grace.
- Anomaly-policy API and dashboard editor with server-side validation and persistent settings.
- Bounded telemetry-history query model with server-side downsampling for 24-hour, 7-day, 30-day and 90-day ranges.
- Range, bucket, expected-point and missing-point metadata for historical telemetry.
- Richer miner and farm history charts that consume the bounded server-side history model.
- Persistent saved discovery-network profiles with independent enabled/disabled state.
- Multi-network ASIC discovery for one selected saved network or all enabled saved networks.
- Per-network discovery status, duration and result counts.
- Source-network metadata and deterministic IP deduplication for aggregated discovery results.
- Dashboard management for saved discovery networks.

### Changed

- Miner and farm history charts now preserve measured zero readings and break lines across missing telemetry instead of presenting missing samples as real zero values.
- History loading, empty-data and API-error states clear stale chart data and expose missing-bucket information with explicit local timestamps.
- Anomaly scanning reads the current persisted policy dynamically, so policy changes do not require an application restart.
- Discovery can now cover multiple saved RFC1918 networks while retaining the existing manual single-network scan flow.

### Safety and compatibility

- Default anomaly thresholds preserve the previous 0.3.0 behavior until an operator explicitly changes them.
- Anomaly policy changes affect detection only and do not automatically control ASICs.
- Historical APIs remain bounded for long time ranges and do not fabricate or interpolate missing telemetry measurements.
- Discovery remains restricted to RFC1918 IPv4 networks and preserves the existing per-network host-count limit.
- Saved discovery profiles reject invalid, public, oversized and overlapping CIDRs.
- Multi-network discovery is bounded to a maximum of eight selected profiles and scans networks sequentially.
- Discovery remains read-only until an operator explicitly imports a discovered ASIC.
- Existing single-network discovery remains available.
- Scheduler, control, maintenance, backup, doctor, transactional-upgrade and Remote Web behavior from 0.3.0 remain part of the supported public application.

## [0.3.0] - 2026-09-11

Operational-safety release focused on making public OpenASICManager installations easier to back up, diagnose, upgrade and maintain without weakening the application's privilege boundaries.

### Added

- Safe backup and restore tooling for the standard public installation layout.
- Consistent online SQLite backups using the SQLite backup API instead of copying a live database file directly.
- Backup manifests with SHA-256 checksums, file sizes and source-version metadata.
- Backup verification including checksum validation and SQLite `PRAGMA quick_check`.
- Restore safeguards including explicit confirmation, service-state checks, ownership/mode preservation and rollback on partial restore failure.
- Read-only `openasicmanager-doctor` diagnostics for release metadata, systemd state, `/health`, SQLite integrity, inventory/scheduler summary, environment-file permissions, Remote Web/nginx state, virtualenv dependencies and free disk space.
- Human-readable and JSON doctor output suitable for operator use and automated preflight checks.
- Transactional public-release upgrade tooling for supported installations starting at version 0.2.0.
- Upgrade preflight, verified backup, target staging, fresh virtualenv preparation and dependency validation before production downtime.
- Atomic application-tree switching with exact target-version health verification and doctor postflight validation.
- Automatic rollback of the previous application tree, virtualenv, systemd units and verified database/environment backup when a target upgrade fails after switch-over.
- Recovery handling for failures after service shutdown but before the application-tree switch.
- Automatic Remote ASIC Web nginx reconciliation through a dedicated root-owned systemd oneshot service and timer.
- Idempotent Remote Web reconciliation: unchanged generated configuration causes no nginx validation or reload.
- Automatic rollback of generated nginx content and the managed `sites-enabled` symlink when `nginx -t` or nginx reload fails.
- Regression tests covering maintenance tooling, rollback paths, Remote Web inventory convergence and systemd wiring.

### Changed

- Fresh installs now install the backup, doctor, upgrade and Remote Web synchronization maintenance commands with executable permissions.
- Fresh installs include the Remote Web synchronization service/timer while keeping the main OpenASICManager application process unprivileged.
- The public upgrader installs and rolls back newly introduced maintenance systemd units transactionally.
- Remote Web configuration can now converge automatically after miner additions, removals and IP changes instead of requiring an administrator to rerun the nginx generator manually.
- Remote Web synchronization is skipped cleanly on systems where nginx is not installed.

### Safety and compatibility

- Production upgrades do not depend on a Git working tree and never require `git pull` in the active installation.
- Configuration and the SQLite database remain outside the application tree during successful upgrades.
- No secret values are intentionally emitted in backup manifests, doctor output or upgrade reports.
- The unprivileged web application is not granted nginx or root privileges; nginx synchronization runs in a separate privileged oneshot service.
- nginx is reloaded only after a real configuration change and a successful `nginx -t` validation.
- Public transactional upgrades are supported from 0.2.0 and newer public releases; migration from historical private/legacy 1.5.2 deployments remains intentionally outside the generic public upgrade contract.
- Existing ASIC-control behavior, scheduler semantics, telemetry, alerts, Telegram behavior and fresh-install conservative defaults are intended to remain compatible with 0.2.0.

## [0.2.0] - 2026-09-10

Architecture-focused release that decomposes the original FastAPI monolith without intentionally changing ASIC-control behavior.

### Changed

- `app/app.py` is now the application composition root: runtime wiring, lifecycle, middleware, router registration and dashboard entry point.
- HTTP endpoints are split into dedicated routers under `app/api/`.
- Firmware-specific Bitmain Stock and Awesome / AnthillOS behavior is isolated in `app/drivers/`.
- Control, scheduler, telemetry, anomaly, monitoring, inventory, notification and audit logic is split into explicit policy, service, analytics and repository layers where appropriate.
- Direct database access is restricted to `app/db.py` and repository modules.
- The dashboard HTML template is stored separately under `app/ui/` instead of being embedded in the Python application module.
- Runtime version reporting now uses shared application version metadata and is checked against the repository `VERSION` file.

### Added

- Focused regression tests for the extracted subsystems and API routers.
- Permanent architecture-boundary tests that prevent direct database access outside persistence modules and prevent API routers from importing the application composition root.
- Dedicated repository helpers for notification context, scheduler persistence, control jobs, inventory state, telemetry, anomalies and audit records.

### Fixed

- Restored the telemetry history-statistics HTTP route to its intended handler during the route extraction pass.
- Removed stale imports, empty monolith section markers and obsolete application-root implementation code left behind by subsystem extraction.

### Compatibility

- Existing public API behavior, scheduler semantics, verified control operations, anomaly thresholds, Telegram behavior and Remote ASIC Web behavior are intended to remain compatible with 0.1.2.
- Fresh installations still start with no configured miners, no scheduler rules, the global scheduler disabled, Telegram disabled and Remote ASIC Web disabled.
- No production deployment migration is performed by this release itself.

## [0.1.2] - 2026-09-03

Public release packaging fixes.

### Fixed

- Remote Web nginx generator is installed with executable permissions.
- Quick Start now includes the complete Git clone command.
- Removed outdated 0.1.0 wording from uninstall documentation.

## [0.1.1] - 2026-09-03

First public release candidate after fresh-install review.

### Fixed

- New installations no longer receive farm-specific scheduler rules.
- Global scheduler remains disabled on a clean installation.
- Fixed first-run nginx Basic Auth password-file creation.
- Replaced placeholder Git clone command with the real repository URL.
- Fixed Remote Web cookie-domain example.
- Removed hardcoded Europe/Moscow and MSK scheduler labels from the public application.
- Scheduler UI and API now use the configured application timezone.

## [0.1.0] - 2026-09-03

Initial public release.

### Added

- FastAPI web management interface.
- RFC1918 IPv4 ASIC discovery.
- Bitmain Stock firmware support.
- Awesome / AnthillOS firmware support.
- Automatic driver, model and firmware detection.
- AUTO and MANUAL firmware metadata modes.
- Centralized ASIC telemetry.
- Telemetry history.
- Search and dashboard filters.
- Editable scheduler rules.
- Per-ASIC scheduling.
- Manual scheduler overrides.
- Verified Pause and Resume jobs.
- Verified ASIC reboot jobs.
- Anomaly detection.
- Audit logging.
- Telegram notifications.
- Farm summary notifications.
- HTTPS nginx deployment helper.
- Optional Remote ASIC Web.
- Generic full-IP Remote Web hostnames.
- Generated Remote Web nginx configuration.
- systemd application service.
- Automatic firmware-detection systemd timer.
- Environment-based configuration.
- Installation script.

### Validated hardware

- Antminer T21.

### Validated firmware

- Bitmain Stock.
- Awesome Miner / AnthillOS based firmware.

### Notes

This is the first public OpenASICManager release.

The internal production development history used a different version sequence.
Public semantic versioning starts at 0.1.0.
