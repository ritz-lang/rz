#!/bin/bash
# Resolve through /bin/resolvd against two hermetic DNS servers, on a
# virtio-net and an e1000e (tools/resolvd_session.py).
#
#   bash projects/harland/tools/test_resolvd_boot.sh
#
# Two boots, or one with NIC=virtio|e1000e; tools/session_suite.sh has the
# environment it takes (SKIP_BUILD, BOOT_TIMEOUT, KEEP_WORK, OVMF_CODE).
# Exit: 0 passed; 1 a check failed; 3 a required tool is missing.

set -u
case "${NIC:-both}" in
    both) tests=(net/resolvd net-e1000e/resolvd); unset NIC ;;
    *) tests=(net/resolvd) ;;
esac
exec bash "$(dirname "${BASH_SOURCE[0]}")/session_suite.sh" "${tests[@]}"
