#!/bin/bash
# /bin/tempest-dump dumps a page of a hermetic server (tools/dump_session.py).
#
#   bash projects/tempest/tools/test_indium_boot.sh
#
# One boot; tools/session_suite.sh (harland) has the
# environment it takes (SKIP_BUILD, BOOT_TIMEOUT, KEEP_WORK, OVMF_CODE, NIC).
# Exit: 0 passed; 1 a check failed; 3 a required tool is missing.

set -u
exec bash "$(dirname "${BASH_SOURCE[0]}")/../../harland/tools/session_suite.sh" net/tempest
