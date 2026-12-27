#!/bin/bash
# ritz1 and ritz-lsp report diagnostics on the guest
# (tools/program_session.py).
#
#   bash projects/harland/tools/test_ritz1_boot.sh
#
# One boot, on TCG without KVM; REQUIRE_KVM=1 makes that a SKIP (exit 0); tools/session_suite.sh has the
# environment it takes (SKIP_BUILD, BOOT_TIMEOUT, KEEP_WORK, OVMF_CODE).
# Exit: 0 passed; 1 a check failed; 3 a required tool is missing.

set -u
ALLOW_TCG=1 exec bash "$(dirname "${BASH_SOURCE[0]}")/session_suite.sh" console/ritz1
