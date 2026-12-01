# Tuya Cloud API: first authenticated read-only diagnostic

Status: development probe only. No changes to the running OpenASICManager
v0.9.1 service, no electricity switching, and no new persistent secrets.

## 1. Configure the Tuya developer project

1. Open https://platform.tuya.com/ and create a cloud project named
   `OpenASICManager-Power`, with development method `Smart Home`.
2. Select the Data Center **matching the Region of the Smart Life
   account**, not the host's public IP or physical location.
3. Enable the services required by the device status endpoint:
   `IoT Core` and relevant smart home services. Review trials and pricing.
4. Choose `Devices > Link App Account > Add App Account`, then confirm
   the QR authorization in Smart Life.
5. Under `Devices > All Devices`, locate one electrical breaker,
   copy its Tuya **Device ID**, and verify the devices appear in this
   project. Do not copy its credentials, local key or token to chat.

The developer console shows a `Client ID` and `Client Secret` in
the project's Authorization Key section. They will be read by the
diagnostic from an interactive hidden prompt only.

Official documentation:
- https://developer.tuya.com/en/docs/developer/apply-cloud-api-key?id=Kff30z8sv62ah
- https://developer.tuya.com/en/docs/iot/Platform_Configuration_smarthome?id=Kamcgamwoevrx
- https://developer.tuya.com/en/docs/cloud/1ef1a3044b?id=Kconf2usgnfwo

## 2. Run on the DEVELOPMENT checkout, not the live service

Use the existing separate source checkout. The commands below do not
restart the running service, change the production virtual environment
or modify physical devices. They require a working Internet connection
and access to PyPI.

    cd /root/projects/openasicmanager
    git switch main
    git pull --ff-only
    python3 -m venv /var/tmp/openasic-tuya-probe-venv
    /var/tmp/openasic-tuya-probe-venv/bin/python -m pip install --disable-pip-version-check tuya-connector-python
    /var/tmp/openasic-tuya-probe-venv/bin/python scripts/tuya_cloud_probe.py

The diagnostic prompts for Data Center, Client ID, Client Secret
(hidden) and one Device ID. **Never send credentials in a screenshot
or the console transcript**. Stop on any authentication failure.

The probe uses only the official SDK's OAuth token acquisition and
a single `GET /v1.0/iot-03/devices/{device_id}/status` request.
It reports *raw* Tuya status codes and primitive values; units and
scale factors must be obtained from the device's specification before
interpreting volts, amps, watts or kWh. A status value must not be
treated as a command to switch the relay.

Do not turn on the SDK's DEBUG logging: it can include token responses.

## 3. Next integration after a successful probe

- Confirm model-specific status datapoints and scales from read-only
  specification and status API responses.
- Keep Tuya Client Secret in server-local access-restricted
  configuration, separate from the public inventory and Git.
- Map each of the 30 Tuya Device IDs to the private IPv4 inventory
  only after checking in the Smart Life/Keenetic device lists.
- Poll responsibly within account quota with stale/UNKNOWN semantics.
- Do not offer ON/OFF until independent electrical safety acceptance.
- Never auto-recover a protective trip or switch power based on
  missing miner connectivity.

## 4. Offline tests

    cd /root/projects/openasicmanager
    PYTHONPATH=app python3 -m unittest discover -s tests -p test_tuya_cloud_probe.py -v

The tests use fakes and do not call the Tuya API.
