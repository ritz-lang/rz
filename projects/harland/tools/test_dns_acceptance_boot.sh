#!/bin/bash
# DNS end to end on fakelan, a hermetic LAN (tools/dns_acceptance_session.py).
#
#   bash projects/harland/tools/test_dns_acceptance_boot.sh
#
# One boot for each NIC of NICS (default "virtio e1000e"); tools/session_suite.sh has the
# environment it takes (SKIP_BUILD, BOOT_TIMEOUT, KEEP_WORK, OVMF_CODE).
# Exit: 0 passed; 1 a check failed; 3 a required tool is missing.

set -u
rc=0
for nic in ${NICS:-virtio e1000e}; do
    NIC="$nic" bash "$(dirname "${BASH_SOURCE[0]}")/session_suite.sh" lan/dns-acceptance || rc=$?
done
exit "$rc"
