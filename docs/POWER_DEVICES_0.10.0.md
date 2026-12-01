# OpenASICManager 0.10.0: Smart Life power-devices foundation

Status: **development only**, read-only, not deployed to production v0.9.1.

## Scope

Power switching equipment must be modeled independently of ASIC miners.
A circuit may supply multiple ASICs. An ASIC PAUSED state is **not**
physical proof that electrical load may be switched off safely.

This feature adds an independent **Power / Электропитание** page at
\`/power\` and a JSON endpoint \`/api/power/devices\`. The feature is
disabled by default, both endpoints return HTTP 404 when disabled,
and the existing main dashboard receives a navigation link only when
enabled.

The initial source is a local, manually curated, **metadata-only**
JSON inventory. There is deliberately **no Tuya session, HTTP cloud
connection, local TCP socket, discovery scan, stored local key, relay
command, automatic power recovery, timer or device state polling**.
Reported status is explicitly \`UNVERIFIED\`, and all electrical metrics
are \`null\`. The UI labels this "Не проверено", not "off".

## Configuration

The optional existing server environment file
\`/etc/openasicmanager/openasicmanager.env\` may eventually include:

    POWER_DEVICES_ENABLED=1
    POWER_DEVICES_CATALOG_PATH=/etc/openasicmanager/power-devices.json

The default is \`POWER_DEVICES_ENABLED=0\`. After a separately reviewed
release and approval, create the private inventory file from the
versioned \`docs/power-devices.example.json\`, which starts with an empty
list and contains no credentials.

Per-device metadata fields are:

- \`id\`: unique alphanumeric-with-hyphen/underscore stable identifier.
- \`name\`: operator-selected power circuit name.
- \`model\`: manufacturer/model if confirmed.
- \`ip\`: optional RFC1918 IPv4 string, required for \`tuya_lan\`.
- \`transport\`: \`unverified\`, \`tuya_lan\`, or \`tuya_cloud\`.
- \`asic_names\`: optional array of inventory names of ASICs powered
  by this circuit (mapping is **informational only**).

The catalog parser rejects unexpected keys, especially
\`local_key\`, \`device_id\`, \`client_secret\`, \`token\`, \`password\`,
\`dps\`, and \`relay_on\`. Do not place credentials or actual command
DPS values in this file, in Git or in chat.

## Real Tuya integration acceptance gates

Wi-Fi devices exposed in Smart Life may use a Tuya local protocol.
For supported models, local status can be obtained using a compatible
protocol client after discovering the device **ID**, the **local key**,
the **protocol version**, and the relevant **datapoints** (DPS).
An IP address alone cannot authenticate local commands. Some Smart
Life switches use a Zigbee gateway or other radio and lack a direct
LAN API. Cloud Tuya may require an authorized developer project,
correct data center, credentials and API entitlement.

Before implementing a real driver:

1. Obtain the manufacturer, exact model and a screenshot of the
   Smart Life device information / capabilities from the operator.
   Never request account passwords, local keys or access tokens in chat.
2. Confirm network reachability from the OpenASICManager host to
   the device, or choose Tuya cloud. Only non-disruptive
   connectivity checks are permitted initially.
3. Identify the read-only status DPs and electrical metric scale
   for that exact firmware, without assuming DP 1 is a relay switch.
4. Implement a read-only adapter and masked diagnostics with a
   synthetic parser/test fixture. No external connections from unit
   tests. Unreachable or stale devices stay UNKNOWN, never OFF.
5. For future ON/OFF support, require separate authorization,
   audited operator confirmation, action cooldown, safety interlocks,
   idempotent retry rules, device feedback confirmation and clear
   separation from the ASIC schedule. Fail closed if power and
   miner mappings are inconsistent.
6. Never attempt to override a safety trip, leakage/overcurrent
   protection, electrical interlock or breaker lockout. Never
   automatically re-energize a tripped circuit.
7. Confirm proper electrician-approved hardware ratings, a manual
   isolation procedure, and safe cool-down/shutdown of all consumers
   before any production switching test.

The module is prepared for this next step but **does not claim to
support live Smart Life devices yet**.

## Developer smoke tests

    cd /root/projects/openasicmanager
    PYTHONPATH=app /opt/openasicmanager/venv/bin/python -m unittest discover \
      -s tests -p test_power_devices_foundation.py -v

No system services, existing production configuration, active
scheduler, ASIC management or electricity supply are modified by
running these tests.

## Preventing repeat of the 30 November outage

The availability incident is being investigated with HOSTKEY.
This electrical power module has no permission to interpret server
health, VPN loss, or unavailable ASICs as an instruction to switch
an electrical circuit. The independent connectivity watchdog in
0.10.0 remains separate and opt-in.
