#!/bin/bash
# Golden test for tzdemo (examples/tier2_stdlib/67_tz): ritzlib.tz over
# POSIX TZ rules, with no zoneinfo file and no $TZ read.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./tzdemo linked to that compiler's build. The offsets, transition instants
# and fold/gap resolutions were checked against Python's zoneinfo for
# America/New_York, Europe/Berlin and Australia/Sydney, whose current rules
# these POSIX strings are.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want='utc:
  at 1700000000: 0 UTC (standard)
  local 2024-07-04T12:00:00: 2024-07-04T12:00:00Z
EST5EDT,M3.2.0,M11.1.0:
  at 1710053999: -18000 EST (standard)
  at 1710054000: -14400 EDT (daylight)
  at 1730613599: -14400 EDT (daylight)
  at 1730613600: -18000 EST (standard)
  local 2024-07-04T12:00:00: 2024-07-04T16:00:00Z
  local 2024-03-10T02:30:00: nonexistent
  local 2024-11-03T01:30:00: ambiguous, 2024-11-03T05:30:00Z or 2024-11-03T06:30:00Z
CET-1CEST,M3.5.0,M10.5.0/3:
  at 1711846799: 3600 CET (standard)
  at 1711846800: 7200 CEST (daylight)
  at 1729990799: 7200 CEST (daylight)
  at 1729990800: 3600 CET (standard)
  local 2024-07-04T12:00:00: 2024-07-04T10:00:00Z
  local 2024-03-31T02:30:00: nonexistent
  local 2024-10-27T02:30:00: ambiguous, 2024-10-27T00:30:00Z or 2024-10-27T01:30:00Z
AEST-10AEDT,M10.1.0,M4.1.0/3:
  at 1700000000: 39600 AEDT (daylight)
  at 1720000000: 36000 AEST (standard)
<+0545>-5:45:
  at 1700000000: 20700 +0545 (standard)
  local 2024-07-04T12:00:00: 2024-07-04T06:15:00Z
from_tz :EST5EDT,M3.2.0,M11.1.0:
  at 1720000000: -14400 EDT (daylight)
from_tz   UTC0  :
  at 1720000000: 0 UTC (standard)
from_posix : error: bad POSIX TZ string: no zone name
from_posix E5: error: bad POSIX TZ string: a malformed zone name
from_posix EST: error: bad POSIX TZ string: a malformed or too-wide offset
from_posix EST25: error: bad POSIX TZ string: a malformed or too-wide offset
from_posix EST5EDT: error: bad POSIX TZ string: a DST name with no start and end rules
from_posix EST5EDT,M13.2.0,M11.1.0: error: bad POSIX TZ string: a malformed transition rule
from_posix EST5EDT,M3.2.0,M11.1.0x: error: bad POSIX TZ string: text after the end rule
parse a short text: error: the time zone file is truncated
parse a header without the magic: error: the file is not a TZif time zone
parse a header with version X: error: unsupported TZif version byte 88'

out=$(./tzdemo 2>"$T"/err); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]]        || fail "tzdemo: exit $rc, want 0"
[[ "$out" == "$want" ]] || fail "tzdemo: stdout
--- got ---
$out
--- want ---
$want"
[[ -z "$err" ]]         || fail "tzdemo: stderr '$err', want nothing"

echo "tzdemo: all cases passed"
