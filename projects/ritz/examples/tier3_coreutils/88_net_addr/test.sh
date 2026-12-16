#!/bin/bash
# Golden test for netaddrdemo (examples/tier3_coreutils/88_net_addr):
# ritzlib.net_addr, ritzlib.happy_eyeballs and ritzlib.net_record.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./netaddrdemo linked to that compiler's build. The connect race runs only
# against 127.0.0.1 sockets the program opens and holds itself, and prints which
# address answered, never a port. Off Harland the network records are
# ENOSYS once the buffer is long enough.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want='-- IP addresses
192.168.1.20 -> 192.168.1.20 (private)
127.0.0.1 -> 127.0.0.1 (loopback)
224.0.0.251 -> 224.0.0.251 (multicast)
2001:0db8:0000:0000:0000:0000:0000:0001 -> 2001:db8::1 (global)
fe80::1 -> fe80::1 (link-local)
fd00::7 -> fd00::7 (unique local)
:: -> :: (unspecified)
::ffff:10.0.0.1 -> ::ffff:10.0.0.1 (global)
256.1.1.1 -> error: IPv4 octet over 255
01.2.3.4 -> error: IPv4 octet with a leading zero
1::2::3 -> error: more than one `::`
-- socket addresses
10.0.0.1:8080 -> port 8080, scope 0, 10.0.0.1:8080
[::1]:53 -> port 53, scope 0, [::1]:53
[fe80::1%2]:22 -> port 22, scope 2, [fe80::1%2]:22
::1:53 -> error: an IPv6 host and port need brackets
10.0.0.1 -> error: socket address has no port
10.0.0.1:70000 -> error: port over 65535
-- mapping
192.0.2.1 mapped: ::ffff:192.0.2.1
and back: 192.0.2.1
-- ordering and interleaving
resolver order: [2001:db8::2]:443 192.0.2.9:443 [2001:db8::1]:443 [2001:db8::3]:443 192.0.2.1:443
attempt order: [2001:db8::2]:443 192.0.2.9:443 [2001:db8::1]:443 192.0.2.1:443 [2001:db8::3]:443
sorted: 192.0.2.1:443 192.0.2.9:443 [2001:db8::1]:443 [2001:db8::2]:443 [2001:db8::3]:443
attempt delay: default 250 ms, 10 ms clamps to 100, 1 min to 2000
-- connect race on 127.0.0.1
refused first, listening second: the listener accepted
only a refused port: Connection refused
no addresses: no addresses to connect to
-- Harland network records
net info into 4 bytes: EINVAL
net info into 12 bytes: ENOSYS
network exchange: ENOSYS'

out=$(./netaddrdemo 2>"$T"/err); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]]        || fail "netaddrdemo: exit $rc, want 0"
[[ "$out" == "$want" ]] || fail "netaddrdemo: stdout
--- got ---
$out
--- want ---
$want"
[[ -z "$err" ]]         || fail "netaddrdemo: stderr '$err', want nothing"

echo "netaddrdemo: all cases passed"
