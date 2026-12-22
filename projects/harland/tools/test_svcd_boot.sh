#!/bin/bash
# svcd starts, confines and restarts a service from its manifest
# (tools/svcd_session.py).
#
#   bash projects/harland/tools/test_svcd_boot.sh
#
# One boot; tools/session_suite.sh has the
# environment it takes (SKIP_BUILD, BOOT_TIMEOUT, KEEP_WORK, OVMF_CODE).
# Exit: 0 passed; 1 a check failed; 3 a required tool is missing.

set -u
exec bash "$(dirname "${BASH_SOURCE[0]}")/session_suite.sh" console/svcd
