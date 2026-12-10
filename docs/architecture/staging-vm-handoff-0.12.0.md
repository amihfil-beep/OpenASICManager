# OpenASICManager 0.12.0 — dedicated staging VM handoff

The operator approved using a separate isolated test VM. **This document does not authorize physical power control or production deployment.**

## Suggested VM sizing

- Ubuntu Server 24.04 LTS.
- 2 vCPU / 4 GiB RAM / 30 GiB disk.
- Private NIC, isolated test network, outbound access for GitHub/OS packages only if explicitly required.
- **No routes and no firewall access to actual ASIC or Tuya equipment.** A disconnected internal interface or per-VM network ACL is preferred to relying on an application setting.
- Do not use the running production OpenASICManager 0.11.2 VM or the production Tuya worker.

## Host preparation — read-only preflight

After the VM is created, run the following in a login shell on the **staging VM**; this reads host status only and produces a single text report:

```bash
git clone --branch feature/0.12.0-power-ipc-m4b --single-branch https://github.com/amihfil-beep/OpenASICManager.git /tmp/openasicmanager-staging-src
cd /tmp/openasicmanager-staging-src
bash scripts/staging/collect-host-preflight.sh
cat /tmp/openasicmanager-staging-preflight.txt
```

The branch is in a draft PR. It must not be used for a production install. The commands above neither install nor start any Power module. The report may include IP addresses and route information: share it only via a trusted channel.

## Preconditions before any staging execution

1. Confirm this is the isolated VM by hostname, VM platform inventory and network isolation.
2. Review exact signed package, entrypoint, imports and systemd service.
3. Review the existing staging activation API which currently accepts caller-provided boolean attestations; do not treat these as proof that the host is staging.
4. Implement a real local authenticated health probe and verify the source of the readiness result.
5. Establish safe test-only UID/GID, root-owned immutable runtime, unit permissions and filesystem isolation.
6. Rehearse interrupted start, successful start, health failure, one-time stop and manual recovery.
7. Keep real Tuya actuation disabled, including circuit 1.1 feeding ASIC-081 and missing circuit 1.15.

## Control point

Once the read-only preflight report and VM network isolation are verified, proceed with non-actuating staging setup and offline acceptance. A separate explicit decision is required to permit live physical power control or production rollout. No PR merge is implied by choosing a staging VM.
