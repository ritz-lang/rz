#!/bin/bash
# Log in on the serial console through authd (tools/login_session.py).
#
#   bash projects/harland/tools/test_login_boot.sh
#
# Two boots of one storage disk; tools/session_suite.sh has the
# environment it takes (SKIP_BUILD, BOOT_TIMEOUT, KEEP_WORK, OVMF_CODE).
# Exit: 0 passed; 1 a check failed; 3 a required tool is missing.

set -u
exec bash "$(dirname "${BASH_SOURCE[0]}")/session_suite.sh" net-e1000e/login
