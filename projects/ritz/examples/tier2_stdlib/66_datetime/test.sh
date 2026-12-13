#!/bin/bash
# Golden test for datetimedemo (examples/tier2_stdlib/66_datetime): civil
# time, RFC 3339, HTTP and git dates through ritzlib.datetime.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./datetimedemo linked to that compiler's build. Every value below was
# checked against Python's datetime and calendar.timegm.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want='from_unix 1700000000: 2023-11-14T22:13:20Z
  weekday: Tuesday (Tue)
  iso week: 2023 week 46
  rfc3339 at +05:30: 2023-11-15T03:43:20+05:30
  imf-fixdate: Tue, 14 Nov 2023 22:13:20 GMT
  git raw at -08:00: 1700000000 -0800
  git default at -08:00: Tue Nov 14 14:13:20 2023 -0800
from_unix -1: 1969-12-31T23:59:59Z
from_unix 1700000000 + 1ns: 2023-11-14T22:13:20.000000001Z
from_unix nanos 1000000000: error: nanoseconds 1000000000 are out of range
from_unix day 100000001: error: day count 100000001 is outside +/-100000000
from_civil 2024-02-29 12:00:00: 2024-02-29T12:00:00Z
  to_unix: 1709208000
  weekday: Thursday (Thu)
from_civil 1969-07-20 20:17:40: 1969-07-20T20:17:40Z
  to_unix: -14182940
  weekday: Sunday (Sun)
from_civil 2023-02-29: error: day 29 is out of range
from_civil 2023-11-14 24:00:00: error: hour 24 is out of range
from_civil 10000-01-01: error: year 10000 is out of range
to_unix of minute 60: error: minute 60 is out of range
iso week 2021-01-01: 2020 week 53
iso week 2024-12-30: 2025 week 1
iso week 1969-07-20: 1969 week 29
leap 1900: no
leap 2000: yes
leap 2023: no
leap 2024: yes
leap 0: yes
leap -4: yes
days_from_civil 1970-01-01: 0
days_from_civil 2000-03-01: 11017
days_from_civil 2023-13-01: error: month 13 is out of range
civil_from_days 0: year 1970 month 1 day 1
civil_from_days 19675: year 2023 month 11 day 14
civil_from_days -719468: year 0 month 3 day 1
civil_from_days -100000001: error: day count -100000001 is outside +/-100000000
offset zero: 0
offset from_seconds 3600: 3600
offset from_seconds -50400: -50400
offset from_seconds 50401: error: offset is outside -14:00..=+14:00
offset from_parts +05:30: 19800
offset from_parts -09:30: -34200
offset from_parts +14:30: error: offset is outside -14:00..=+14:00
parse_rfc3339 2023-11-15T03:43:20.5+05:30: 2023-11-14T22:13:20.500000000Z
parse_rfc3339 1985-04-12T23:20:50.52Z: 1985-04-12T23:20:50.520000000Z
parse_rfc3339 1996-12-19T16:39:57-08:00: 1996-12-20T00:39:57Z
parse_rfc3339 2023-11-15: error: the date text is too short
parse_rfc3339 2023-13-15T00:00:00Z: error: month 13 is out of range
parse_rfc3339 2023-1x-15T00:00:00Z: error: month: `1x`
parse_rfc3339 2023-11-15T03:43:20+15:00: error: offset: `+15:00`
parse_rfc3339 2023-11-15T03:43:20Z junk: error: unexpected text ` junk`
parse_http_date Sun, 06 Nov 1994 08:49:37 GMT: 1994-11-06T08:49:37Z
parse_http_date Sunday, 06-Nov-94 08:49:37 GMT: 1994-11-06T08:49:37Z
parse_http_date Sun Nov  6 08:49:37 1994: 1994-11-06T08:49:37Z
parse_http_date Sun, 06 Nov 1994 08:49:37 UTC: error: zone: `UTC`
parse_http_date Sun, 06 Foo 1994 08:49:37 GMT: error: month: `Foo`
parse_http_date Sun, 06 Nov 1994: error: the date text is too short
parse_git_date 1700000000 +0200: 1700000000 at offset 7200
parse_git_date Tue Nov 14 14:13:20 2023 -0800: 1700000000 at offset -28800
parse_git_date 1700000000 +2500: error: offset: `+2500`
parse_git_date 1700000000 +0200 extra: error: unexpected text `extra`'

out=$(./datetimedemo 2>"$T"/err); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]]      || fail "datetimedemo: exit $rc, want 0"
[[ "$out" == "$want" ]] || fail "datetimedemo: stdout
--- got ---
$out
--- want ---
$want"
[[ -z "$err" ]]       || fail "datetimedemo: stderr '$err', want nothing"

echo "datetimedemo: all cases passed"
