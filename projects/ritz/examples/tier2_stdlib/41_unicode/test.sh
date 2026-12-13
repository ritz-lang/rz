#!/bin/bash
# Golden tests for unitext (examples/tier2_stdlib/41_unicode): ritzlib.utf8
# and ritzlib.utf16. The encodings are the Unicode standard's for U+0041,
# U+00E9, U+20AC and U+1F600; WTF-8's for the lone surrogates.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./unitext linked to that compiler's build.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

# expect <want-exit> <want-stdout> <want-stderr> -- args...
expect() {
    local want_rc="$1" want_out="$2" want_err="$3"; shift 4
    local out err rc
    out=$(./unitext "$@" 2>"$T"/err); rc=$?
    err=$(cat "$T"/err)
    [[ "$rc" == "$want_rc" ]]   || fail "unitext $*: exit $rc, want $want_rc"
    [[ "$out" == "$want_out" ]] || fail "unitext $*: stdout
--- got ---
$out
--- want ---
$want_out"
    [[ "$err" == "$want_err" ]] || fail "unitext $*: stderr '$err', want '$want_err'"
}

# --- one code point of each UTF-8 length ---
expect 0 'byte 0: U+0061, 1 bytes, utf16 column 0
byte 1: U+00E9, 2 bytes, utf16 column 1
byte 3: U+20AC, 3 bytes, utf16 column 2
byte 6: U+1F600, 4 bytes, utf16 column 3
bytes: 10
code points: 4
utf16 length: 5
utf16: 0061 00e9 20ac d83d de00
round trip: same' "" -- chars "aé€😀"

# --- malformed bytes are a unit each, and U+FFFD in UTF-16 ---
expect 0 'byte 0: U+DCFF, 1 bytes, utf16 column 0
byte 1: U+0078, 1 bytes, utf16 column 1
byte 2: U+DCC3, 1 bytes, utf16 column 2
bytes: 3
code points: 3
utf16 length: 3
utf16: fffd 0078 fffd
round trip: changed' "" -- chars $'\xffx\xc3'

# --- columns: inside a sequence, inside a surrogate pair, past the end ---
expect 0 'byte 4 is utf16 column 3
utf16 column 4 is byte 6
boundary at or after byte 4: 6' "" -- col "aé€😀" 4
expect 0 'byte 8 is utf16 column 5
utf16 column 8 is byte 10
boundary at or after byte 8: 10' "" -- col "aé€😀" 8
expect 0 'byte 99 is utf16 column 5
utf16 column 99 is byte 10
boundary at or after byte 10: 10' "" -- col "aé€😀" 99

# --- the streaming decoder: a sequence split across chunks completes;
#     a lead byte inside a sequence cuts it and is pushed again ---
expect 0 'chunk 0
e2: pending
82: pending
chunk 1
ac: U+20AC
41: U+0041
chunk 2
ff: invalid
chunk 3
f0: pending
9f: pending
chunk 4
e2: cuts the sequence before it
e2: pending' "" -- stream e282 ac41 ff f09f e2

# --- encoding code points; a surrogate and U+110000 are not code points ---
expect 0 'U+0041: utf8 41, utf16 0041
U+00E9: utf8 c3a9, utf16 00e9
U+20AC: utf8 e282ac, utf16 20ac
U+1F600: utf8 f09f9880, utf16 d83d de00
U+D800: utf8 eda080, not a code point
U+110000: utf8 efbfbd, not a code point' "" -- encode 41 e9 20ac 1f600 d800 110000

# --- UTF-16 units: a pair, then two lone surrogates ---
expect 0 'unit 0: U+0061, 1 units
unit 1: U+1F600, 2 units
unit 3: lone surrogate dc00
unit 4: lone surrogate d83d
text: lone surrogate U+DC00 at UTF-16 index 3
lossy: 61f09f9880efbfbdefbfbd
wtf8: 61f09f9880edb080eda0bd' "" -- units 61 d83d de00 dc00 d83d
expect 0 'unit 0: U+0048, 1 units
unit 1: U+0069, 1 units
text: Hi
lossy: 4869
wtf8: 4869' "" -- units 48 69

# --- WTF-8 back to units, and its errors ---
expect 0 'utf16: d83d' "" -- wtf8 eda0bd
expect 1 "" "unitext: overlong WTF-8 sequence at byte 0" -- wtf8 c0af
expect 1 "" "unitext: truncated WTF-8 sequence at byte 1" -- wtf8 61e282
expect 1 "" "unitext: WTF-8 code point above U+10FFFF at byte 0" -- wtf8 f4908080

# --- concat rejoins a pair split across two runs ---
expect 0 'wtf8: 61f09f988062
utf16: 0061 d83d de00 0062' "" -- concat 61eda0bd edb88062
expect 0 'wtf8: eda0bd61
utf16: d83d 0061' "" -- concat eda0bd 61

# --- arguments that are not hex, and usage ---
expect 2 "" "unitext: not a hex number: 'zz'" -- encode zz
expect 2 "" "unitext: not hex bytes: 'abc'" -- stream abc
expect 2 "" "unitext: not a hex number: '-1'" -- col x -1
expect 2 "" "usage: unitext chars TEXT | col TEXT N | stream HEX... | encode CP... | units UNIT... | wtf8 HEX | concat HEX HEX" -- chars

echo "unitext: all cases passed"
