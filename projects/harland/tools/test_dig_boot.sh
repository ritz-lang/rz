#!/bin/bash
# /bin/dig against a hermetic DNS server, on a virtio-net and an e1000e, and
# with no @server on a LAN whose lease names one (tools/dig_session.py).
#
#   bash projects/harland/tools/test_dig_boot.sh
#
# Three boots, or two with NIC=virtio|e1000e; tools/session_suite.sh has the
# environment it takes (SKIP_BUILD, BOOT_TIMEOUT, KEEP_WORK, OVMF_CODE).
# Exit: 0 passed; 1 a check failed; 3 a required tool is missing.

set -u
case "${NIC:-both}" in
    both) tests=(net/dig net-e1000e/dig lan/dig-lease); unset NIC ;;
    *) tests=(net/dig lan/dig-lease) ;;
esac
exec bash "$(dirname "${BASH_SOURCE[0]}")/session_suite.sh" "${tests[@]}"
