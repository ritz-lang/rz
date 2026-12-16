#!/bin/bash
# Golden test for unicodedemo (examples/tier2_stdlib/78_unicode_text):
# ritzlib.unicode, ritzlib.unicode.grapheme, ritzlib.unicode.width and
# ritzlib.unicode_normalization.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./unicodedemo linked to that compiler's build. The normalization and
# category lines agree with Python's unicodedata for Unicode 16.0.0.
set -uo pipefail
# Scratch from mktemp -d, removed only by this trap: gates share /tmp.
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

cat > "$T"/want <<'WANT'
ascii: bytes 5  code points 5  graphemes 5  columns 5  cjk columns 5
cafe, composed: bytes 5  code points 4  graphemes 4  columns 4  cjk columns 5
cafe, decomposed: bytes 6  code points 5  graphemes 4  columns 4  cjk columns 4
japanese: bytes 9  code points 3  graphemes 3  columns 6  cjk columns 6
hangul syllables: bytes 9  code points 3  graphemes 3  columns 6  cjk columns 6
devanagari conjunct: bytes 9  code points 3  graphemes 1  columns 1  cjk columns 1
flag: bytes 8  code points 2  graphemes 1  columns 2  cjk columns 2
family: bytes 18  code points 5  graphemes 1  columns 2  cjk columns 2
ambiguous width: bytes 4  code points 2  graphemes 2  columns 2  cjk columns 4
clusters of cafe, decomposed: [c][a][f][é]
clusters of a flag and text: [🇯🇵][ ][o][k]
clusters of a family and text: [👨‍👩‍👧]
width of U+0301 alone: 0
nfd(café): U+0063 U+0061 U+0066 U+0065 U+0301
nfc(nfd(café)) == café: yes
café is NFC: yes
café is NFD: no
nfd(café) is NFC: no
nfd(café) is NFD: yes
nfd(한): U+1112 U+1161 U+11AB, 1 grapheme, 2 columns
nfc(nfd(한)) == 한: yes
a + dot above + dot below:
  as written: U+0061 U+0307 U+0323
  nfd: U+0061 U+0323 U+0307
  nfc: U+1EA1 U+0307
ﬁle: nfc ﬁle, nfkc file, nfkd bytes 4
ＡＢＣ: nfc ＡＢＣ, nfkc ABC, nfkd bytes 3
x²: nfc x², nfkc x2, nfkd bytes 2
U+0041 Lu  width 1  xid start yes  xid continue yes  space no  -
U+00E9 Ll  width 1  xid start yes  xid continue yes  space no  -
U+0301 Mn  width 0  xid start no  xid continue yes  space no  -
U+0037 Nd  width 1  xid start no  xid continue yes  space no  digit
U+0663 Nd  width 1  xid start no  xid continue yes  space no  digit
U+3000 Zs  width 2  xid start no  xid continue no  space yes  -
U+65E5 Lo  width 2  xid start yes  xid continue yes  space no  -
U+1F600 So  width 2  xid start no  xid continue no  space no  -
decimal value of U+0663: 3
full upper of U+00DF: U+0053 U+0053
case fold of U+1E9E: U+0073 U+0073
simple lower of U+0130: U+0069
WANT

./unicodedemo > "$T"/got 2> "$T"/err; rc=$?
[[ "$rc" == 0 ]]   || fail "unicodedemo: exit $rc, want 0"
diff -u "$T"/want "$T"/got || fail "unicodedemo: stdout differs (- want, + got)"
[[ -s "$T"/err ]] && fail "unicodedemo: stderr '$(cat "$T"/err)', want nothing"

echo "unicodedemo: all cases passed"
