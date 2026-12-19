#!/usr/bin/env bash
# desktop_mac.sh: print a random locally administered, unicast MAC
# (02:xx:xx:xx:xx:xx), one line: the bridged desktop NIC's address, made once
# per storage disk by the Makefile (NET_MAC_FILE).
set -euo pipefail
od -An -N5 -tx1 /dev/urandom | tr -s ' \n' ' ' | sed 's/^ *//; s/ *$//' |
    awk '{ printf "02"; for (i = 1; i <= NF; i++) printf ":%s", $i; printf "\n" }'
