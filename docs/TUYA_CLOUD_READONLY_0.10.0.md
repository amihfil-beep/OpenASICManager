# Tuya Cloud API (Smart Life) — read-only field validation

Version target: 0.10.0. **No production rollout; default power devices feature remains disabled**. The first step is one automatic breaker and only cloud **GET** requests.

## Developer account setup (do not enter secrets in GitHub or chat)

1. Log in to https://platform.tuya.com/ and create or open a Cloud Project.
2. Select **Smart Home** development method, and verify **IoT Core** availability and associated fees before subscribing. There may be a trial or paid subscription requirement.
3. Select the **data center that actually serves the Smart Life app account**. This depends on the registration region, not VPS IP.
4. Go to **Devices → Link App Account → Add App Account → Tuya App Account Authorization** and scan the QR code using the existing **Smart Life** mobile app. Confirm linking and locate devices under **All Devices**.
5. On the project's Overview/Authorization Key panel, read the Client ID and Client Secret **privately**. From All Devices, privately identify one breaker Device ID. Do not copy secret, device ID or access token to issues, chat, shell history or reports.
6. Confirm required service/API access (such as IoT Core and relevant Smart Home basic device status API); if denied, check linked Smart Life account, project authorization and data center.

Official Tuya references:
- https://developer.tuya.com/en/docs/developer/apply-cloud-api-key?id=Kff30z8sv62ah
- https://developer.tuya.com/en/docs/iot/link-devices?id=Ka471nu1sfmkl
- https://developer.tuya.com/en/docs/iot/new-singnature?id=Kbw0q34cs2e5g
- https://developer.tuya.com/en/docs/cloud/1ef1a3044b?id=Kconf2usgnfwo
- https://developer.tuya.com/en/docs/cloud/2faa3c9f3d?id=Kconf3gjbtziq

## First isolated read-only check (on openasicmanager-01)

Work only in the Git source checkout, not the active installation, so production v0.9.1 stays unchanged. After the branch is merged and pulled locally, run:

    cd /root/projects/openasicmanager
    /opt/openasicmanager/venv/bin/python scripts/tuya-cloud-readonly-check

The interactive CLI asks for one project data center name, Client ID, Client Secret, and device ID via masked input. No credentials are placed on a command line or stored in files. No device write command, HTTP POST, UDP discovery or local TCP connection is performed. Two authorized HTTPS GET requests are made:
1. GET /v1.0/token?grant_type=1
2. GET /v1.0/iot-03/devices/{device_id}/status

After the successful first real Smart Life breaker status test, the probe also executes a separate authorized **GET /v1.0/iot-03/devices/{device_id}/specification** request. Only the device's reported status DP code, type, unit and numeric scale are shown; any device command definitions in the returned specification are ignored. If this API is not authorized, the earlier status results remain available and the specification is clearly marked unavailable.

For a real example, raw values `cur_voltage=2398`, `cur_power=55`, `cur_current=42` are *consistent with* `239.8 V`, `5.5 W` and `42 mA` using commonly published Tuya device scales. **Do not yet hard-code** this interpretation in the product without confirmation from the requested device specification. `add_ele=2` is not equivalent to a lifetime total of 2 kWh; supported models can assign additional-electricity semantics or different precision.

The output is deliberately limited to DP codes, types and **raw** numeric/boolean values. Strings/complex values are masked. **Do not assume Tuya raw numeric datapoints equal physical volts, amperes, watts or kWh.** Physical unit scaling must be established from the device-specific Tuya specification and checked against actual Smart Life screen readings.

A future multi-device status endpoint supports a maximum of **20 device IDs per call**, so a 30-device poll uses at least two batches. Polling rate must honor the project entitlement and server limits; do not assume unlimited free requests. The current CLI makes a single-device call only.

## Safety boundary

- No relay control, device reboot, automation or electrical-power schedule.
- No automatic energizing after a protective trip or safety lockout.
- Unreachable or stale devices must be UNKNOWN, not OFF.
- No device ID or secret is stored in the optional metadata catalog.
- No HTTP API endpoints for switching are created in OpenASICManager.
- The Tuya cloud response is not yet incorporated into UI until device DP mapping and credentials storage are separately accepted.
- Cloud is a dependency; server-side API availability alone does not establish that a device is physically reachable/energized.
