# Power Control 0.11.0: supervised 1.1 trial readiness

Status: DEVELOPMENT ONLY / REAL POWER DISPATCH DISABLED

## Confirmed hardware information

- Tuya Central Europe, device label 1.1, category dlq, SY1 WiFi switch with metering.
- Breaker 1.1 exclusively feeds ASIC-081, IPv4 192.168.1.81.
- OpenASICManager miners.id for this ASIC: 5. This is not the final IP octet.
- Live Tuya GET returned switch=true, voltage=245.1 V, current=0.041 A,
  power=5.9 W, fault=0, cloud_online=true.
- Server config exists in /etc/openasicmanager/tuya-cloud.json, uid=0,
  permissions 0600. No secrets should enter the repository.
- No active ASIC jobs were reported during the operator's last DB check.
  This observation becomes invalid immediately after the check.
- User confirmed a person can be available at the electrical panel
  for manual recovery during a future supervised test.

## Contracts completed in the release branch

- Tuya Boolean switch signing, request envelope and an isolated sender.
- Read-only live GET and schema-based SY1 electric telemetry decoding.
- Exact-IP ASIC lookup, active job query and physical manifest parser.
- Independent readback status and fail-closed observation checks.
- Offline dispatch lifecycle reducer: PREPARED -> SEND_STARTED ->
  RESULT_REPORTED. Unfinished SEND_STARTED is UNKNOWN, never auto-retry.
- A reported relay target does NOT prove electrical contact continuity.
- ON after OFF is a separate operation with independent authorization.
- Return of the miner to service must be checked separately after ON.

## Remaining implementation before electrical acceptance

1. Authenticated operator action, identity and per-action one-time approval
   must be verified by an authority independent from browser headers.
2. Dedicated network dispatcher and its root-controlled authorization
   boundary need explicit review; the Unix worker remains network-isolated.
3. Commit SEND_STARTED durably before any potential Tuya POST. Existing
   dispatch ledger still has its irreversible SQL dispatch_enabled=0 gate.
4. Ensure an interrupted request never retries and cannot leave two
   concurrently active operations on the same circuit.
5. Read fresh Tuya state through authenticated GET before every action,
   verify fault=0 and current ASIC jobs, check live readback after POST.
6. Establish tested physical operator recovery and explicit ON workflow.
7. Deploy candidate separately, accept it under supervision, and only
   then consider promoting 0.11.0 to production.

## Absolute no-go conditions

- No live OFF/ON via the main web app or its existing preview endpoints.
- No switching based solely on a successful Tuya API response.
- No switching using a cached power snapshot for an authorization decision.
- No automatic ON or OFF retries after errors or timeouts.
- No implicit activation by publishing or merging this PR.

Production v0.10.1 and breaker 1.1 remain unchanged by development.
