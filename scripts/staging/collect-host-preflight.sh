#!/usr/bin/env bash
# OpenASICManager 0.12.0 read-only staging preflight.
set -Eeuo pipefail

OUT="/tmp/openasicmanager-staging-preflight.txt"
if [[ -L "$OUT" ]]; then
  printf '%s\n' "ERROR: report symlink not allowed" >&2
  exit 2
fi
umask 077
exec > >(tee "$OUT") 2>&1

printf '===== OPENASICMANAGER 0.12.0 STAGING PREFLIGHT =====\n'
date -u '+UTC: %Y-%m-%dT%H:%M:%SZ'
printf 'Kernel: '; uname -sr
printf 'Hostname: '; hostname
printf 'User: '; id -un
printf 'EUID: %s\n' "$EUID"
printf '\n===== OPERATING SYSTEM =====\n'
if [[ -r /etc/os-release ]]; then
  grep -E '^(PRETTY_NAME|VERSION_ID|ID)=' /etc/os-release
fi
printf '\n===== CAPACITY =====\n'
nproc
free -h
df -h /
printf '\n===== RUNTIME TOOLS =====\n'
command -v python3 >/dev/null && python3 --version || true
command -v git >/dev/null && git --version || true
command -v systemctl >/dev/null && systemctl --version | head -n 1 || true
printf '\n===== STAGING SERVICE EXISTS? (READ ONLY) =====\n'
if command -v systemctl >/dev/null; then
  systemctl is-enabled openasicmanager-module-power.service 2>&1 || true
  systemctl is-active openasicmanager-module-power.service 2>&1 || true
fi
printf '\n===== NETWORK INTERFACES / ROUTES =====\n'
if command -v ip >/dev/null; then
  ip -brief address || true
  ip -4 route show || true
  ip -6 route show || true
fi
printf '\n===== FIREWALL STATUS (READ ONLY) =====\n'
if command -v ufw >/dev/null; then ufw status 2>&1 || true; fi
if command -v nft >/dev/null && (( EUID == 0 )); then
  nft list ruleset 2>&1 || true
fi
printf '\n===== STAGING OWNERSHIP CHECK =====\n'
for folder in /opt/openasicmanager /opt/openasicmanager/module-exec \
              /opt/openasicmanager/module-exec/power \
              /var/lib/openasicmanager/module-runtime; do
  if [[ -e "$folder" || -L "$folder" ]]; then
    stat -c '%n %F owner=%U group=%G mode=%a' -- "$folder"
  else
    printf 'NOT PRESENT: %s\n' "$folder"
  fi
done
printf '\n===== STAGING SAFETY =====\n'
printf '%s\n' 'PREFLIGHT ONLY; no production changes; no service start; no Tuya calls.'
printf '%s\n' 'A listed route does not prove that physical devices are unreachable.'
printf '%s\n' 'Verify network isolation before any staging activation.'
printf '\n===== FINISHED =====\n'
