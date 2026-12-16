#!/bin/bash
# Golden test for terminaldemo (examples/tier3_coreutils/87_terminal): the
# terminal modules with neither stdin nor stdout a TTY.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./terminaldemo linked to that compiler's build. stdin is /dev/null and
# stdout a pipe, so the pager passes its text through; the terminal the
# program reads keys from is a pty it opens itself (/dev/ptmx).
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want=$(cat <<'WANT'
== keys ==
text "hé":
  Char('h') press
  Char(U+00E9) press
legacy "\e[A\e[3~\eOP\x03\x0D\x7F":
  Up press
  Delete press
  F1 press
  Ctrl('c') press
  Enter press
  Backspace press
alt-x "\ex":
  Escape press
  Char('x') press
lone escape "\e":
  Escape (flushed: nothing followed in time)
kitty "\e[97;5u\e[97;1:2u\e[97;1:3u\e[57441;2u":
  Ctrl('a')+ctrl press
  Char('a') repeat
  Char('a') release
  Mod(Shift)+shift press
kitty arrows "\e[1;3A\e[1;6:3D":
  Up+alt press
  Left+shift+ctrl release
flags answer "\e[?11u":
  the terminal reports key flags 11
== escapes ==
screen: \e[?1049h\e[2J\e[30;1H\e[K
moves: \e[2A\e[5C\e[1G\e[s\e[u\e[?25l\e[?25h
style: \e[0;1;38;5;1merror\e[0;4;38;2;204;204;204;48;2;38;79;120mpicked\e[0m
key flags: \e[>11u\e[?u\e[<u\e[?1049l
== palette ==
ansi 0: #000000
ansi 1: #CD3131
ansi 2: #0DBC79
ansi 3: #E5E510
ansi 4: #2472C8
ansi 5: #BC3FBC
ansi 6: #11A8CD
ansi 7: #E5E5E5
ansi 8: #666666
ansi 9: #F14C4C
ansi 10: #23D18B
ansi 11: #F5F543
ansi 12: #3B8EEA
ansi 13: #D670D6
ansi 14: #29B8DB
ansi 15: #E5E5E5
foreground: #CCCCCC
background: #1E1E1E
cursor: #AEAFAD
selection: #264F78
== timedread ==
readable while empty: no
empty pipe, 20 ms: timed out
readable once written: yes
written pipe: read 5 bytes
closed pipe: end of input
== term ==
pipe window size: ENOTTY
pipe raw mode: ENOTTY
pty size: 30x100
pty echoes: yes, canonical: yes
termios_raw echoes: no, canonical: no
raw mode: yes
raw pty echoes: no
keys typed into the master:
  Char('q')
  Down
  Ctrl('c')
nothing more typed:
  no key
a lone ESC typed:
  Escape
restored: raw no
restored pty echoes: yes
== pager ==
stdout a pipe: active no
  passed through
stdout a pipe: exit 0
less, not a tty: active no
  paged text
less, not a tty: exit 0
cat on a tty: active no
  paged text
cat on a tty: exit 0
tr on a tty: active yes
  PAGED TEXT
tr on a tty: exit 0
WANT
)

out=$(./terminaldemo </dev/null 2>"$T"/err); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]]        || fail "terminaldemo: exit $rc, want 0"
[[ "$out" == "$want" ]] || fail "terminaldemo: stdout
--- got ---
$out
--- want ---
$want"
[[ -z "$err" ]]         || fail "terminaldemo: stderr '$err', want nothing"

echo "terminaldemo: all cases passed"
