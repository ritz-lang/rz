#!/bin/bash
# /bin/deckard clones, fetches and pushes over ssh against a hermetic OpenSSH
# (tools/deckard_ssh_session.py).
#
#   bash projects/harland/tools/test_deckard_ssh_boot.sh
#
# One boot; tools/session_suite.sh has the
# environment it takes (SKIP_BUILD, BOOT_TIMEOUT, KEEP_WORK, OVMF_CODE, NIC).
# Exit: 0 passed; 1 a check failed; 3 a required tool is missing.

set -u
exec bash "$(dirname "${BASH_SOURCE[0]}")/session_suite.sh" net/deckard-ssh
