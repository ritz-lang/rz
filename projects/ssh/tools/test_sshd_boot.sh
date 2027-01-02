#!/bin/bash
# The host's OpenSSH logs in to the image's /bin/sshd
# (harland's tools/sshd_session.py), and `sudo` in a login is approved by a key
# in its forwarded agent (tools/ssh_elevation_session.py), and each login has
# a job and a session of its own (tools/ssh_logins_session.py).
#
#   bash projects/ssh/tools/test_sshd_boot.sh
#
# One boot; tools/session_suite.sh (harland) has the
# environment it takes (SKIP_BUILD, BOOT_TIMEOUT, KEEP_WORK, OVMF_CODE, NIC).
# Exit: 0 passed; 1 a check failed; 3 a required tool is missing.

set -u
exec bash "$(dirname "${BASH_SOURCE[0]}")/../../harland/tools/session_suite.sh" net/sshd net/ssh-elevation net/ssh-logins
