#!/bin/bash
# Golden tests for urlparts (examples/tier2_stdlib/46_url): ritzlib.url.
# The join cases are RFC 3986 §5.4.1's normal examples against its base,
# http://a/b/c/d;p?q.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./urlparts linked to that compiler's build.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

# expect <want-exit> <want-stdout> <want-stderr> -- args...
expect() {
    local want_rc="$1" want_out="$2" want_err="$3"; shift 4
    local out err rc
    out=$(./urlparts "$@" 2>"$T"/err); rc=$?
    err=$(cat "$T"/err)
    [[ "$rc" == "$want_rc" ]]   || fail "urlparts $*: exit $rc, want $want_rc"
    [[ "$out" == "$want_out" ]] || fail "urlparts $*: stdout
--- got ---
$out
--- want ---
$want_out"
    [[ "$err" == "$want_err" ]] || fail "urlparts $*: stderr '$err', want '$want_err'"
}

# --- every part; normalising lowercases scheme and host, drops the
#     default port and uppercases percent-encoding, and nothing else ---
expect 0 'absolute: yes, authority: yes, ip: no
scheme: HTTP
userinfo: User:pw
host name: Example.COM
port: 80
path: /a/%7e/b
query: q=1
fragment: Frag
default port: 80
text: HTTP://User:pw@Example.COM:80/a/%7e/b?q=1#Frag
normal: http://User:pw@example.com/a/%7E/b?q=1#Frag' "" -- parse 'HTTP://User:pw@Example.COM:80/a/%7e/b?q=1#Frag'

# --- IP hosts are parsed addresses, printed in canonical form ---
expect 0 'absolute: yes, authority: yes, ip: yes
scheme: https
userinfo: (none)
host address: 2001:db8::1
port: 8443
path: /x
query: (none)
fragment: (none)
default port: 443
text: https://[2001:db8::1]:8443/x
normal: https://[2001:db8::1]:8443/x' "" -- parse 'https://[2001:DB8::1]:8443/x'
expect 0 'absolute: no, authority: yes, ip: yes
scheme: (none)
userinfo: (none)
host address: 10.0.0.1
port: (none)
path: /p
query: (none)
fragment: (none)
text: //10.0.0.1/p
normal: //10.0.0.1/p' "" -- parse '//10.0.0.1/p'

# --- no authority: an opaque path ---
expect 0 'absolute: yes, authority: no, ip: no
scheme: a
userinfo: (none)
host name: (none)
port: (none)
path: b
query: (none)
fragment: (none)
default port: (none)
text: a:b
normal: a:b' "" -- parse 'a:b'

# --- RFC 3986 §5.4.1 ---
expect 0 'g -> http://a/b/c/g
./g -> http://a/b/c/g
g/ -> http://a/b/c/g/
/g -> http://a/g
//g -> http://g
?y -> http://a/b/c/d;p?y
#s -> http://a/b/c/d;p?q#s
../g -> http://a/b/g
../../../g -> http://a/g
g;x?y#s -> http://a/b/c/g;x?y#s
 -> http://a/b/c/d;p?q
. -> http://a/b/c/' "" -- join 'http://a/b/c/d;p?q' g ./g g/ /g //g '?y' '#s' ../g ../../../g 'g;x?y#s' '' .
expect 0 'http://x/%zz -> invalid percent-encoding in `/%zz`' "" -- join http://a/ http://x/%zz

# --- percent-encoding is per component; '%' itself is always encoded ---
expect 0 'a%20b/c%3Fd%25e' "" -- encode path 'a b/c?d%e'
expect 0 'a%20b/c?d&e=f%23g' "" -- encode query 'a b/c?d&e=f#g'
expect 0 'a%23b' "" -- encode fragment 'a#b'
expect 0 'Ex%20ample%3A80' "" -- encode host 'Ex ample:80'
expect 0 'u:p%40x' "" -- encode userinfo 'u:p@x'
expect 0 'a b/c' "" -- decode 'a%20b%2Fc'

# --- errors ---
expect 1 "" "urlparts: invalid port \`99999\`" -- parse 'http://h:99999/'
expect 1 "" "urlparts: invalid percent-encoding in \`%4\`" -- decode '%4'
expect 1 "" "urlparts: invalid scheme \`ht tp\`" -- parse 'ht tp://x'
expect 2 "" "usage: urlparts parse URL | join BASE REF... | encode host|userinfo|path|query|fragment TEXT | decode TEXT" -- encode scheme x

echo "urlparts: all cases passed"
