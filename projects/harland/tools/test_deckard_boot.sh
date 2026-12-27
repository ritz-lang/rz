#!/bin/bash
# /bin/deckard clones, fetches, commits and pushes over HTTP and HTTPS against
# git's own server (tools/deckard_session.py).
#
#   bash projects/harland/tools/test_deckard_boot.sh
#
# One boot; tools/session_suite.sh has the
# environment it takes (SKIP_BUILD, BOOT_TIMEOUT, KEEP_WORK, OVMF_CODE, NIC).
# Exit: 0 passed; 1 a check failed; 3 a required tool is missing.

set -u
exec bash "$(dirname "${BASH_SOURCE[0]}")/session_suite.sh" net/deckard
